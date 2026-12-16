"""Synthetic Sindh plate generator (Ajrak-style + legacy) for OCR bootstrap.

Synthetic data supplements real plate crops (<=50% of training mix) and is
never used for validation.  Plates: white=private, yellow=commercial,
green=government (new Ajrak), legacy yellow/black private, black/white
commercial, small two-line motorcycle plates.  Serials avoid I/O/U.
"""
from __future__ import annotations

import csv
import random
import string
from pathlib import Path

STYLES = {
    # name: (background, text, border)
    "ajrak_white": ((245, 245, 240), (20, 20, 20), (160, 30, 40)),
    "ajrak_yellow": ((245, 200, 30), (20, 20, 20), (160, 30, 40)),
    "ajrak_green": ((20, 110, 60), (245, 245, 240), (245, 245, 240)),
    "legacy_yellow": ((240, 190, 20), (15, 15, 15), (15, 15, 15)),
    "legacy_black": ((25, 25, 25), (245, 245, 245), (245, 245, 245)),
}
_LETTERS = [c for c in string.ascii_uppercase if c not in "IOU"]


def random_serial(rng: random.Random) -> str:
    return "".join(rng.choices(_LETTERS, k=3)) + "".join(
        rng.choices(string.digits, k=3))


def render_plate(serial: str, style: str, rng: random.Random,
                 two_line: bool = False):
    from PIL import Image, ImageDraw, ImageFilter, ImageFont

    bg, fg, border = STYLES[style]
    w, h = (220, 180) if two_line else (360, 110)
    img = Image.new("RGB", (w, h), bg)
    draw = ImageDraw.Draw(img)
    draw.rectangle([2, 2, w - 3, h - 3], outline=border, width=4)
    if style.startswith("ajrak"):  # geometric Ajrak-ish border pattern
        for x in range(8, w - 8, 18):
            draw.polygon([(x, 6), (x + 6, 12), (x, 18), (x - 6, 12)], fill=border)
            draw.polygon([(x, h - 18), (x + 6, h - 12), (x, h - 6),
                          (x - 6, h - 12)], fill=border)
    try:
        font = ImageFont.truetype("DejaVuSans-Bold.ttf", 64 if not two_line else 56)
        small = ImageFont.truetype("DejaVuSans-Bold.ttf", 20)
    except OSError:
        font = small = ImageFont.load_default()
    draw.text((10, 8), "SINDH", fill=fg, font=small)
    if two_line:
        draw.text((w // 2, h // 2 - 34), serial[:3], fill=fg, font=font, anchor="mm")
        draw.text((w // 2, h // 2 + 34), serial[3:], fill=fg, font=font, anchor="mm")
    else:
        draw.text((w // 2, h // 2 + 8), f"{serial[:3]}-{serial[3:]}",
                  fill=fg, font=font, anchor="mm")
    # Camera-like degradation: rotation, blur, brightness, noise.
    img = img.rotate(rng.uniform(-4, 4), expand=False, fillcolor=bg)
    if rng.random() < 0.5:
        img = img.filter(ImageFilter.GaussianBlur(rng.uniform(0.4, 1.4)))
    factor = rng.uniform(0.55, 1.15)
    img = img.point(lambda p: max(0, min(255, int(p * factor))))
    return img


def generate(out_dir: Path, count: int, seed: int = 42) -> Path:
    rng = random.Random(seed)
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = []
    styles = list(STYLES)
    for i in range(count):
        serial = random_serial(rng)
        style = rng.choice(styles)
        two_line = rng.random() < 0.18
        img = render_plate(serial, style, rng, two_line)
        name = f"synth_{i:06d}_{serial}.jpg"
        img.save(out_dir / name, quality=rng.randint(55, 92))
        rows.append({"image_path": name, "plate_text": serial,
                     "plate_region": "PK-SD", "style": style,
                     "two_line": int(two_line), "source": "synthetic"})
    manifest = out_dir / "annotations.csv"
    with manifest.open("w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return manifest
