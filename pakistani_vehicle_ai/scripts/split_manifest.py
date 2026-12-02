"""Assign train/validation/test by group_id, never by individual frame."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path


def choose_split(group_id: str, seed: str, train: float, validation: float) -> str:
    digest = hashlib.sha256(f"{seed}:{group_id}".encode("utf-8")).hexdigest()
    value = int(digest[:16], 16) / 0xFFFFFFFFFFFFFFFF
    if value < train:
        return "train"
    if value < train + validation:
        return "validation"
    return "test"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--seed", default="pk-vehicle-v1")
    parser.add_argument("--train", type=float, default=0.70)
    parser.add_argument("--validation", type=float, default=0.15)
    args = parser.parse_args()
    if args.train <= 0 or args.validation <= 0 or args.train + args.validation >= 1:
        parser.error("train and validation must be positive and sum to less than 1")
    groups = set()
    records = []
    with args.input.open(encoding="utf-8") as src:
        for line_no, line in enumerate(src, 1):
            if not line.strip():
                continue
            row = json.loads(line)
            group = row.get("group_id")
            if not isinstance(group, str) or not group.strip():
                raise SystemExit(f"Line {line_no}: group_id is required")
            row["split"] = choose_split(group, args.seed, args.train, args.validation)
            groups.add(group)
            records.append(row)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8", newline="\n") as dst:
        for row in records:
            dst.write(json.dumps(row, ensure_ascii=False) + "\n")
    counts = {name: sum(row["split"] == name for row in records) for name in ("train", "validation", "test")}
    print(f"Wrote {len(records)} images across {len(groups)} groups: {counts}")
    print("Note: hash-based group assignment is deterministic; inspect class balance before training.")


if __name__ == "__main__":
    main()
