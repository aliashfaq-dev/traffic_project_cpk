"""Validate JSONL image annotations and prevent split leakage by group_id."""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

SPLITS = {"train", "validation", "test"}
ASSESS = {"assessable", "not_assessable"}
VISIBILITY = {"clear", "partial", "occluded", "too_small", "not_visible"}


def valid_box(box):
    return (
        isinstance(box, list) and len(box) == 4
        and all(isinstance(v, (int, float)) and 0 <= v <= 1 for v in box)
        and box[0] < box[2] and box[1] < box[3]
    )


def validate_record(record, line_no, root):
    errors = []
    for key in ("image", "group_id", "split", "vehicle", "damage", "decorations", "image_quality"):
        if key not in record:
            errors.append(f"missing {key}")
    image = record.get("image")
    if isinstance(image, str):
        rel = Path(image)
        if rel.is_absolute() or ".." in rel.parts:
            errors.append("image must be a safe relative path")
        elif not (root / rel).is_file():
            errors.append(f"image file not found: {image}")
    if record.get("split") not in SPLITS:
        errors.append("split must be train, validation or test")
    if not isinstance(record.get("group_id"), str) or not record.get("group_id", "").strip():
        errors.append("group_id must be a non-empty stable vehicle/source grouping key")

    vehicle = record.get("vehicle", {})
    if not isinstance(vehicle, dict):
        errors.append("vehicle must be an object")
    else:
        if not valid_box(vehicle.get("bbox")):
            errors.append("vehicle.bbox must be normalized [x1,y1,x2,y2]")
        for key in ("vehicle_type_assessability", "make_model_assessability", "color_assessability"):
            if vehicle.get(key) not in ASSESS:
                errors.append(f"vehicle.{key} must be assessable or not_assessable")
        for value_key, assess_key in (
            ("vehicle_type", "vehicle_type_assessability"),
            ("make", "make_model_assessability"),
            ("model", "make_model_assessability"),
            ("color", "color_assessability"),
        ):
            if vehicle.get(assess_key) == "not_assessable" and vehicle.get(value_key) is not None:
                errors.append(f"{value_key} must be null when {assess_key}=not_assessable")

    for collection in ("damage", "decorations"):
        items = record.get(collection, [])
        if not isinstance(items, list):
            errors.append(f"{collection} must be an array")
            continue
        for idx, item in enumerate(items):
            if not isinstance(item, dict):
                errors.append(f"{collection}[{idx}] must be an object")
                continue
            if not item.get("label"):
                errors.append(f"{collection}[{idx}] missing label")
            if not valid_box(item.get("bbox")):
                errors.append(f"{collection}[{idx}].bbox invalid")
            if item.get("visibility") not in VISIBILITY:
                errors.append(f"{collection}[{idx}].visibility invalid")
            if item.get("text_transcription") and not item.get("text_readable"):
                errors.append(f"{collection}[{idx}] transcription requires text_readable=true")

    return errors


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--dataset-root", required=True, type=Path)
    args = parser.parse_args()
    root = args.dataset_root.resolve()
    split_by_group = defaultdict(set)
    counts = Counter()
    failures = 0
    total = 0

    with args.manifest.open(encoding="utf-8") as handle:
        for line_no, raw in enumerate(handle, 1):
            if not raw.strip():
                continue
            total += 1
            try:
                record = json.loads(raw)
            except json.JSONDecodeError as exc:
                print(f"Line {line_no}: invalid JSON: {exc}")
                failures += 1
                continue
            if not isinstance(record, dict):
                print(f"Line {line_no}: record must be a JSON object")
                failures += 1
                continue
            errors = validate_record(record, line_no, root)
            if errors:
                failures += 1
                for error in errors:
                    print(f"Line {line_no}: {error}")
            else:
                counts[record["split"]] += 1
                split_by_group[record["group_id"]].add(record["split"])

    leaks = {group: sorted(splits) for group, splits in split_by_group.items() if len(splits) > 1}
    for group, splits in leaks.items():
        print(f"LEAKAGE: group_id {group!r} appears in splits {splits}")
    print(f"Records: {total}; valid split counts: {dict(counts)}; invalid records: {failures}; leaking groups: {len(leaks)}")
    raise SystemExit(1 if failures or leaks else 0)


if __name__ == "__main__":
    main()
