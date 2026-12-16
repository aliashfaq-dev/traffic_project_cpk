#!/usr/bin/env python3
"""Fine-tune the timm multi-head make/model/type/colour classifier.

Dataset: CSV manifest with columns
  image,make,model,type,colour,group_id,split,camera_id,source,licence
model is the full label ("Suzuki Mehran"); unknown attributes may be empty
(that head is masked for the row).  Splits MUST be by group_id (vehicle /
source video / camera-day), never by adjacent frames — this script refuses
to train if a group_id appears in more than one split.

Outputs checkpoint {backbone, labels, temperatures, thresholds, state_dict,
metrics} + metrics.json with per-class precision/recall/F1, confusion,
coverage and accepted-accuracy per head.  Targets (held-out Karachi test):
type >=95%, colour >=90% day, make/model >=85% on accepted.  Public-data
bootstrap will usually be below these on CCTV crops; see README.

Example (Kaggle/Colab free GPU):
  python scripts/train_classifier.py --manifest data/classifier/manifest.csv \
      --epochs 25 --batch-size 32 --output runs/classifier/best.pth
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from cpk_rfdetr.classifier import DEFAULT_LABELS, HEADS, build_timm_model  # noqa: E402
from cpk_rfdetr.metrics import classification_report  # noqa: E402

HEAD_COLUMN = {"make": "make", "model": "model", "type": "type", "colour": "colour"}


def load_manifest(path: Path) -> list[dict]:
    rows = list(csv.DictReader(path.open()))
    if not rows:
        raise SystemExit("empty manifest")
    groups: dict[str, set] = defaultdict(set)
    for r in rows:
        groups[r.get("group_id", "")].add(r.get("split", "train"))
    leaked = [g for g, s in groups.items() if g and len(s) > 1]
    if leaked:
        raise SystemExit(f"split leakage: group_id in multiple splits: {leaked[:5]}")
    return rows


def balance_report(rows: list[dict]) -> dict:
    report = {}
    for head in HEADS:
        counts = Counter(r[HEAD_COLUMN[head]] for r in rows if r.get(HEAD_COLUMN[head]))
        report[head] = {"classes_present": len(counts),
                        "min": min(counts.values()) if counts else 0,
                        "max": max(counts.values()) if counts else 0,
                        "counts": dict(counts.most_common())}
    return report


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--backbone", default="convnext_tiny")
    ap.add_argument("--epochs", type=int, default=25)
    ap.add_argument("--batch-size", type=int, default=32)
    ap.add_argument("--lr", type=float, default=3e-4)
    ap.add_argument("--image-size", type=int, default=224)
    ap.add_argument("--output", default="runs/classifier/best.pth")
    ap.add_argument("--export-onnx", action="store_true")
    ap.add_argument("--allow-research-data", action="store_true",
                    help="required if manifest contains non-commercial sources; "
                         "such checkpoints are benchmark-only, never production")
    args = ap.parse_args()

    rows = load_manifest(Path(args.manifest))
    nc_sources = sorted({r.get("source", "") for r in rows
                         if "non-commercial" in (r.get("licence", "").lower())
                         or r.get("research_only") == "1"})
    if nc_sources and not args.allow_research_data:
        raise SystemExit(
            f"manifest contains non-commercial/research-only sources {nc_sources}; "
            "remove them for production training or pass --allow-research-data "
            "for a benchmark-only checkpoint")
    print(json.dumps({"balance": balance_report(rows)}, indent=1)[:4000])

    import torch
    from PIL import Image
    from torch import nn
    from torch.utils.data import DataLoader, Dataset, WeightedRandomSampler
    from torchvision import transforms

    labels = DEFAULT_LABELS
    label_index = {h: {label: i for i, label in enumerate(labels[h])} for h in HEADS}
    base = Path(args.manifest).parent
    train_tf = transforms.Compose([
        transforms.Resize((args.image_size, args.image_size)),
        transforms.RandomHorizontalFlip(),
        transforms.ColorJitter(brightness=0.35, contrast=0.35, saturation=0.15),
        transforms.RandomRotation(6),
        transforms.ToTensor(),
        transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225]),
        transforms.RandomErasing(p=0.15),
    ])
    eval_tf = transforms.Compose([
        transforms.Resize((args.image_size, args.image_size)),
        transforms.ToTensor(),
        transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225]),
    ])

    class DS(Dataset):
        def __init__(self, subset, tf):
            self.rows, self.tf = subset, tf

        def __len__(self):
            return len(self.rows)

        def __getitem__(self, i):
            r = self.rows[i]
            img = Image.open(base / r["image"]).convert("RGB")
            targets = {}
            for head in HEADS:
                value = (r.get(HEAD_COLUMN[head]) or "").strip()
                targets[head] = label_index[head].get(value, -100)
            return self.tf(img), targets

    splits = {s: [r for r in rows if r.get("split", "train") == s]
              for s in ("train", "val", "test")}
    if not splits["train"] or not splits["val"]:
        raise SystemExit("manifest needs train and val splits")
    device = "cuda" if torch.cuda.is_available() else "cpu"
    print(f"device={device} train={len(splits['train'])} val={len(splits['val'])} "
          f"test={len(splits['test'])}")

    # Class-balanced sampling by model label (rarest head drives balance).
    model_counts = Counter(r.get("model") or "unknown" for r in splits["train"])
    weights = [1.0 / model_counts[r.get("model") or "unknown"]
               for r in splits["train"]]
    sampler = WeightedRandomSampler(weights, len(weights), replacement=True)
    train_dl = DataLoader(DS(splits["train"], train_tf),
                          batch_size=args.batch_size, sampler=sampler,
                          num_workers=2)
    model = build_timm_model(args.backbone, labels, pretrained=True).to(device)
    opt = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=0.05)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=args.epochs)
    criterion = nn.CrossEntropyLoss(label_smoothing=0.05, ignore_index=-100)
    head_weights = {"make": 1.0, "model": 1.5, "type": 1.0, "colour": 0.8}

    def run_epoch(dl, train: bool):
        model.train(train)
        total, seen = 0.0, 0
        for x, targets in dl:
            x = x.to(device)
            with torch.set_grad_enabled(train):
                logits = model(x)
                loss = sum(head_weights[h] * criterion(
                    logits[h], targets[h].to(device))
                    for h in HEADS if (targets[h] != -100).any())
            if train:
                opt.zero_grad(); loss.backward(); opt.step()
            total += float(loss) * len(x); seen += len(x)
        return total / max(seen, 1)

    val_dl = DataLoader(DS(splits["val"], eval_tf), batch_size=args.batch_size)
    best_val, best_state = float("inf"), None
    for epoch in range(args.epochs):
        train_loss = run_epoch(train_dl, True)
        with torch.no_grad():
            val_loss = run_epoch(val_dl, False)
        sched.step()
        print(f"epoch {epoch + 1}/{args.epochs} train={train_loss:.4f} val={val_loss:.4f}")
        if val_loss < best_val:
            best_val = val_loss
            best_state = {k: v.cpu().clone() for k, v in model.state_dict().items()}
    model.load_state_dict(best_state)

    # Temperature scaling per head on val (grid search NLL), then evaluate.
    def collect(subset):
        dl = DataLoader(DS(subset, eval_tf), batch_size=args.batch_size)
        all_logits = {h: [] for h in HEADS}
        all_true = {h: [] for h in HEADS}
        model.eval()
        with torch.no_grad():
            for x, targets in dl:
                logits = model(x.to(device))
                for h in HEADS:
                    all_logits[h].append(logits[h].cpu())
                    all_true[h].append(targets[h])
        return {h: torch.cat(all_logits[h]) for h in HEADS}, \
               {h: torch.cat(all_true[h]) for h in HEADS}

    val_logits, val_true = collect(splits["val"])
    temperatures = {}
    for head in HEADS:
        mask = val_true[head] != -100
        best_t, best_nll = 1.0, float("inf")
        for t in [0.5, 0.75, 1.0, 1.25, 1.5, 2.0, 3.0]:
            nll = float(nn.functional.cross_entropy(
                val_logits[head][mask] / t, val_true[head][mask]))
            if nll < best_nll:
                best_t, best_nll = t, nll
        temperatures[head] = best_t

    thresholds = {"make": 0.60, "model": 0.55, "type": 0.60, "colour": 0.55}
    metrics = {"temperatures": temperatures, "balance": balance_report(rows),
               "research_only": bool(nc_sources)}
    for split_name in ("val", "test"):
        if not splits[split_name]:
            continue
        logits, true = collect(splits[split_name])
        metrics[split_name] = {}
        for head in HEADS:
            probs = torch.softmax(logits[head] / temperatures[head], dim=1)
            conf, pred_idx = probs.max(dim=1)
            y_true, y_pred = [], []
            for t, p, c in zip(true[head].tolist(), pred_idx.tolist(), conf.tolist()):
                if t == -100:
                    continue
                y_true.append(labels[head][t])
                y_pred.append(labels[head][p] if c >= thresholds[head] else None)
            metrics[split_name][head] = classification_report(
                y_true, y_pred, labels[head])
            m = metrics[split_name][head]
            print(f"{split_name} {head}: coverage={m['coverage']} "
                  f"acc_accepted={m['accuracy_accepted']} n={m['n']}")

    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    torch.save({"backbone": args.backbone, "labels": labels,
                "temperatures": temperatures, "thresholds": thresholds,
                "image_size": args.image_size, "state_dict": best_state,
                "metrics": metrics}, out)
    (out.parent / "metrics.json").write_text(json.dumps(metrics, indent=1))
    print(f"saved {out} (+ metrics.json)")
    if args.export_onnx:
        dummy = torch.randn(1, 3, args.image_size, args.image_size).to(device)

        class Exporter(torch.nn.Module):
            def __init__(self, m):
                super().__init__(); self.m = m

            def forward(self, x):
                out_ = self.m(x)
                return tuple(out_[h] for h in HEADS)

        torch.onnx.export(Exporter(model).eval(), dummy,
                          str(out.with_suffix(".onnx")),
                          input_names=["image"], output_names=list(HEADS),
                          dynamic_axes={"image": {0: "batch"}},
                          opset_version=17)
        print(f"exported {out.with_suffix('.onnx')}")


if __name__ == "__main__":
    main()
