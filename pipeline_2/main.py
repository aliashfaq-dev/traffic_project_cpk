"""
main.py — CLI entry point.

Usage:
    python main.py --image test_images/car1.jpg
    python main.py --all                          # run all images in test_images/
"""

import argparse
import json
import os
import sys

import inference

RESULTS_FILE = "outputs/results.json"


def save(result: dict, image_path: str) -> str:
    """Append one detection to the single results JSON (replace same image)."""
    os.makedirs("outputs", exist_ok=True)
    name = os.path.basename(image_path)

    records = []
    if os.path.isfile(RESULTS_FILE):
        with open(RESULTS_FILE, encoding="utf-8") as f:
            records = json.load(f)

    records = [r for r in records if r.get("image") != name]
    records.append({"image": name, "make": result["make"], "model": result["model"]})

    with open(RESULTS_FILE, "w", encoding="utf-8") as f:
        json.dump(records, f, indent=2)
    return RESULTS_FILE


def run(image_path: str):
    result = inference.predict(image_path)
    print(json.dumps(result, indent=2))
    out = save(result, image_path)
    print(f"  → saved: {out}", file=sys.stderr)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--image", help="Path to a single car image.")
    parser.add_argument("--all",   action="store_true",
                        help="Process every image in test_images/.")
    args = parser.parse_args()

    if args.all:
        images = [
            os.path.join("test_images", f)
            for f in sorted(os.listdir("test_images"))
            if f.lower().endswith((".jpg", ".jpeg", ".png"))
        ]
        if not images:
            print("No images found in test_images/", file=sys.stderr)
            sys.exit(1)
        for img in images:
            print(f"\n[{os.path.basename(img)}]")
            run(img)
    elif args.image:
        run(args.image)
    else:
        parser.print_help()
        sys.exit(1)


if __name__ == "__main__":
    main()
