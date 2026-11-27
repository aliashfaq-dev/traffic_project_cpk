"""
main.py — CLI entry point for the color + make/model + damage pipeline.

Usage:
    python main.py --image test_images/car1.jpg
    python main.py --all                          # run all images in test_images/
"""

import argparse
import json
import logging
import os
import sys
import tempfile

import config
import inference

log = logging.getLogger("pipeline")

FIELD_ORDER = ["image", "color", "color_confidence", "make", "make_confidence",
               "model", "model_confidence", "damage", "damage_confidence"]

_EMPTY_MAKE = {"make": None, "make_confidence": None,
               "model": None, "model_confidence": None}
_EMPTY_COLOR = {"color": None, "color_confidence": None}
_EMPTY_DAMAGE = {"damage": None, "damage_confidence": None}


def _safe(fn, image_path, default):
    """Run one model; on failure log the error and fall back to nulls."""
    try:
        return fn(image_path)
    except Exception as exc:
        log.error("%s failed for %s: %s", fn.__name__, image_path, exc)
        return default


def run(image_path: str):
    """Run all models on one image and append the combined result."""
    if not os.path.isfile(image_path):
        log.error("Image not found: %s", image_path)

    mm = _safe(inference.predict, image_path, _EMPTY_MAKE)
    color = _safe(inference.predict_color, image_path, _EMPTY_COLOR)
    damage = _safe(inference.predict_damage, image_path, _EMPTY_DAMAGE)

    result = {
        "image": os.path.basename(image_path),
        "color": color["color"],
        "color_confidence": color["color_confidence"],
        "make": mm["make"],
        "make_confidence": mm["make_confidence"],
        "model": mm["model"],
        "model_confidence": mm["model_confidence"],
        "damage": damage["damage"],
        "damage_confidence": damage["damage_confidence"],
    }
    print(json.dumps(result, indent=2))
    log.info("saved %s", save(result))


def save(result: dict) -> str:
    """Append one result to the single results JSON (atomic, replace same image)."""
    os.makedirs(os.path.dirname(config.RESULTS_FILE), exist_ok=True)

    records = []
    if os.path.isfile(config.RESULTS_FILE):
        with open(config.RESULTS_FILE, encoding="utf-8") as f:
            records = json.load(f)

    records = [r for r in records if r.get("image") != result["image"]]
    records.append({k: result[k] for k in FIELD_ORDER})

    directory = os.path.dirname(config.RESULTS_FILE)
    fd, tmp = tempfile.mkstemp(dir=directory, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(records, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, config.RESULTS_FILE)   # atomic swap
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise
    return config.RESULTS_FILE


def _list_images():
    if not os.path.isdir(config.TEST_IMAGES_DIR):
        return []
    return [
        os.path.join(config.TEST_IMAGES_DIR, f)
        for f in sorted(os.listdir(config.TEST_IMAGES_DIR))
        if f.lower().endswith((".jpg", ".jpeg", ".png"))
    ]


def main():
    logging.basicConfig(level=config.LOG_LEVEL,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    parser = argparse.ArgumentParser()
    parser.add_argument("--image", help="Path to a single car image.")
    parser.add_argument("--all", action="store_true",
                        help="Process every image in test_images/.")
    args = parser.parse_args()

    if args.all:
        images = _list_images()
        if not images:
            log.error("No images found in %s", config.TEST_IMAGES_DIR)
            sys.exit(1)
        for img in images:
            log.info("processing %s", os.path.basename(img))
            run(img)
    elif args.image:
        run(args.image)
    else:
        parser.print_help()
        sys.exit(1)


if __name__ == "__main__":
    main()
