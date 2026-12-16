#!/usr/bin/env python3
"""Fine-tune fast-plate-ocr CCT-S v2 on Sindh plate crops.

CSV format (train/val/test): image_path,plate_text,plate_region,source
plate_text without hyphen (ABC123).  Mix: real crops + synthetic
(scripts/generate_synthetic_plates.py, <=50%); validate on REAL crops only.
Data needed: 5-15k transcribed crops for a strong result (2-3k already beats
the global model on Sindh plates).  Target: exact-match >=90% day / >=80%
night on readable plates (>=80px wide), reported by slice after training
with --evaluate.

Wraps the upstream CLI (pip install "fast-plate-ocr[train]"):
  KERAS_BACKEND=torch python scripts/train_plate_ocr.py \
      --train data/plates/train.csv --val data/plates/val.csv \
      --model-config configs/cct_s_v2.yaml --output runs/plate_ocr
Get the CCT-S v2 model config from the fast-plate-ocr repo examples if you
do not have it; plate config is configs/plate_config.yaml in this folder.
"""
from __future__ import annotations

import argparse
import csv
import os
import subprocess
import sys
from pathlib import Path


def check_csv(path: Path, require_real: bool = False) -> int:
    rows = list(csv.DictReader(path.open()))
    if not rows:
        raise SystemExit(f"{path} is empty")
    missing = {"image_path", "plate_text"} - set(rows[0])
    if missing:
        raise SystemExit(f"{path} missing columns {missing}")
    if require_real and all(r.get("source") == "synthetic" for r in rows):
        raise SystemExit(f"{path} is synthetic-only; validation must be real crops")
    synth = sum(1 for r in rows if r.get("source") == "synthetic")
    print(f"{path}: {len(rows)} rows, synthetic={synth} ({synth / len(rows):.0%})")
    return len(rows)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--train", required=True)
    ap.add_argument("--val", required=True)
    ap.add_argument("--model-config", required=True,
                    help="cct_s_v2.yaml from fast-plate-ocr examples")
    ap.add_argument("--plate-config", default="configs/plate_config.yaml")
    ap.add_argument("--weights", default="", help="fine-tune from .keras weights")
    ap.add_argument("--epochs", type=int, default=150)
    ap.add_argument("--batch-size", type=int, default=64)
    ap.add_argument("--output", default="runs/plate_ocr")
    ap.add_argument("--dry-run", action="store_true", help="print command only")
    args = ap.parse_args()

    check_csv(Path(args.train))
    check_csv(Path(args.val), require_real=True)
    cmd = ["fast-plate-ocr", "train",
           "--model-config-file", args.model_config,
           "--plate-config-file", args.plate_config,
           "--annotations", args.train,
           "--val-annotations", args.val,
           "--epochs", str(args.epochs),
           "--batch-size", str(args.batch_size),
           "--output-dir", args.output,
           "--validate-dataset", "warn"]
    if args.weights:
        cmd += ["--weights-path", args.weights]
    env = dict(os.environ, KERAS_BACKEND=os.environ.get("KERAS_BACKEND", "torch"))
    print(" ".join(cmd))
    if args.dry_run:
        return
    result = subprocess.run(cmd, env=env)
    sys.exit(result.returncode)


if __name__ == "__main__":
    main()
