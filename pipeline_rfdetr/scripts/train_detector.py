#!/usr/bin/env python3
"""Fine-tune RF-DETR Medium (vehicle) or Nano (plate) on a COCO dataset.

Dataset layout (COCO JSON, split by camera/day — never adjacent frames):
  <dataset>/train/_annotations.coco.json + images
  <dataset>/valid/_annotations.coco.json + images
  <dataset>/test/_annotations.coco.json  + images
Vehicle classes: the fine taxonomy in cpk_rfdetr.taxonomy (car_hatchback,
car_sedan, suv_crossover, pickup, van, minibus, bus, truck, htv, rickshaw,
motorcycle, bicycle, other_vehicle).  Plate dataset: single class
"license_plate" on vehicle crops, incl. two-line/motorcycle plates and hard
negatives (grilles, signs, stickers).

Data needed (estimates): vehicle 8-20k frames, plate 3-8k boxes.
Example (Kaggle/Colab):
  pip install "rfdetr[train]==1.13.0"
  python scripts/train_detector.py --dataset data/vehicle_coco --size medium \
      --epochs 50 --output runs/vehicle_medium
  python scripts/train_detector.py --dataset data/plate_coco --size nano \
      --epochs 60 --output runs/plate_nano
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def check_dataset(root: Path) -> dict:
    summary = {}
    for split in ("train", "valid", "test"):
        ann = root / split / "_annotations.coco.json"
        if not ann.is_file():
            raise SystemExit(f"missing {ann} (COCO format expected)")
        data = json.loads(ann.read_text())
        cats = [c["name"] for c in data.get("categories", [])]
        summary[split] = {"images": len(data.get("images", [])),
                          "annotations": len(data.get("annotations", [])),
                          "categories": cats}
    print(json.dumps(summary, indent=1))
    return summary


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", required=True)
    ap.add_argument("--size", choices=["medium", "nano"], default="medium")
    ap.add_argument("--epochs", type=int, default=50)
    ap.add_argument("--batch-size", default="auto")
    ap.add_argument("--lr", type=float, default=1e-4)
    ap.add_argument("--output", required=True)
    ap.add_argument("--export-onnx", action="store_true")
    args = ap.parse_args()

    check_dataset(Path(args.dataset))
    from rfdetr import RFDETRMedium, RFDETRNano

    model = RFDETRMedium() if args.size == "medium" else RFDETRNano()
    batch = args.batch_size if args.batch_size == "auto" else int(args.batch_size)
    model.train(dataset_dir=args.dataset, epochs=args.epochs, batch_size=batch,
                lr=args.lr, output_dir=args.output)
    print(f"checkpoints in {args.output}; evaluate mAP50/mAP50:95 per class on "
          "the locked test split before deploying (target vehicle mAP50>=0.90, "
          "plate recall>=0.97 at operating threshold)")
    if args.export_onnx:
        model.export(format="onnx")
        print("ONNX export written (see rfdetr output dir)")


if __name__ == "__main__":
    main()
