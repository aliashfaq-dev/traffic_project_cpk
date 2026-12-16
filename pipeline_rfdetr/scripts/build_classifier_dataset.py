#!/usr/bin/env python3
"""Turn a QA-reviewed manifest into train/val/test splits + balance report.

Splits by group_id (vehicle/source/camera-day), stratified by model where
possible.  Refuses non-commercial sources for the production path unless
--research-only is passed (benchmark checkpoint only).

  python scripts/build_classifier_dataset.py \
      --manifest data/public_classifier/manifest_raw.csv \
      --out data/classifier/manifest.csv
Only rows with qa_status=approved are included.
"""
from __future__ import annotations

import argparse
import csv
import json
import random
from collections import Counter, defaultdict
from pathlib import Path


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--out", default="data/classifier/manifest.csv")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--research-only", action="store_true")
    args = ap.parse_args()

    rows = [r for r in csv.DictReader(Path(args.manifest).open())
            if r.get("qa_status") == "approved"]
    if not rows:
        raise SystemExit("no qa_status=approved rows; human QA first")
    nc = sorted({r.get("source", "") for r in rows
                 if "nc" in (r.get("licence", "").lower())
                 or r.get("research_only") == "1"})
    if nc and not args.research_only:
        raise SystemExit(f"non-commercial sources {nc} in production path; "
                         "remove them or pass --research-only (benchmark only)")

    rng = random.Random(args.seed)
    groups: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        groups[r.get("group_id") or r["image"]].append(r)
    group_ids = list(groups)
    rng.shuffle(group_ids)
    n = len(group_ids)
    split_of = {}
    for i, gid in enumerate(group_ids):
        frac = i / max(n, 1)
        split_of[gid] = "train" if frac < 0.70 else "val" if frac < 0.85 else "test"
    out_rows = []
    for r in rows:
        r = dict(r)
        r["split"] = split_of[r.get("group_id") or r["image"]]
        if args.research_only:
            r["research_only"] = "1"
        out_rows.append(r)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    fields = list(out_rows[0].keys())
    with out.open("w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader(); writer.writerows(out_rows)
    balance = {split: dict(Counter(r["model"] for r in out_rows
                                   if r["split"] == split).most_common())
               for split in ("train", "val", "test")}
    report = {"total": len(out_rows), "research_only": args.research_only,
              "per_split_model_counts": balance,
              "warning": "classes with <200 train images will likely abstain "
                         "often; collect more or merge into Other"}
    (out.parent / "balance_report.json").write_text(json.dumps(report, indent=1))
    print(json.dumps({k: report[k] for k in ("total", "research_only", "warning")},
                     indent=1))
    print(f"manifest -> {out}")


if __name__ == "__main__":
    main()
