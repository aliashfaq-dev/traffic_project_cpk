"""Fine-tune a small YOLO detector on a reviewed Pakistan-specific dataset."""
from __future__ import annotations

import argparse
from pathlib import Path

from ultralytics import YOLO


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", required=True, help="YOLO dataset YAML")
    parser.add_argument("--task", choices=["damage", "decorations", "vehicle"], required=True)
    parser.add_argument("--model", default="yolo11n.pt", help="Pretrained Ultralytics checkpoint")
    parser.add_argument("--epochs", type=int, default=50)
    parser.add_argument("--imgsz", type=int, default=960)
    parser.add_argument("--batch-size", type=int, default=2)
    parser.add_argument("--workers", type=int, default=0)
    parser.add_argument("--project", default="pakistani_vehicle_ai/runs")
    parser.add_argument("--name", default=None)
    args = parser.parse_args()

    data = Path(args.data)
    if not data.is_file():
        parser.error(f"Dataset YAML does not exist: {data}")
    if args.epochs < 1 or args.imgsz < 320 or args.batch_size < 1:
        parser.error("epochs/batch-size must be positive and imgsz must be >= 320")

    model = YOLO(args.model)
    model.train(
        data=str(data),
        task="detect",
        epochs=args.epochs,
        imgsz=args.imgsz,
        batch=args.batch_size,
        workers=args.workers,
        device="cpu",
        amp=False,
        cache=False,
        patience=15,
        close_mosaic=10,
        project=args.project,
        name=args.name or f"pk_{args.task}",
        pretrained=True,
        plots=True,
        verbose=True,
    )


if __name__ == "__main__":
    main()
