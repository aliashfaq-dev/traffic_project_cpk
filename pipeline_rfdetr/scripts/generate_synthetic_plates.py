#!/usr/bin/env python3
"""Generate synthetic Sindh plates (Ajrak white/yellow/green + legacy).

  python scripts/generate_synthetic_plates.py --count 5000 --out data/plates/synthetic
Writes images + annotations.csv (image_path,plate_text,plate_region,style,
two_line,source=synthetic).  Training supplement only, never validation.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from cpk_rfdetr.synthetic_plates import generate  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--count", type=int, default=5000)
    ap.add_argument("--out", default="data/plates/synthetic")
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()
    manifest = generate(Path(args.out), args.count, args.seed)
    print(f"wrote {args.count} synthetic plates, manifest {manifest}")


if __name__ == "__main__":
    main()
