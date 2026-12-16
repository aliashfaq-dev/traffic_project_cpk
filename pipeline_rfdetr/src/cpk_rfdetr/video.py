"""Video ingestion helpers: dedupe hash, blur score, leakage-safe splits.

Splits are by contiguous TIME SEGMENT, never random frames: adjacent frames
of the same vehicle must not land in both train and test.
"""
from __future__ import annotations


def average_hash(gray_rows: list[list[float]], size: int = 8) -> int:
    """aHash of a grayscale image given as rows of numbers (any size)."""
    h = len(gray_rows)
    w = len(gray_rows[0]) if h else 0
    if not h or not w:
        return 0
    small = []
    for i in range(size):
        row = []
        for j in range(size):
            y0, y1 = i * h // size, max(i * h // size + 1, (i + 1) * h // size)
            x0, x1 = j * w // size, max(j * w // size + 1, (j + 1) * w // size)
            vals = [gray_rows[y][x] for y in range(y0, min(y1, h))
                    for x in range(x0, min(x1, w))]
            row.append(sum(vals) / len(vals))
        small.append(row)
    flat = [v for row in small for v in row]
    mean = sum(flat) / len(flat)
    bits = 0
    for v in flat:
        bits = (bits << 1) | int(v >= mean)
    return bits


def hamming(a: int, b: int) -> int:
    return bin(a ^ b).count("1")


def is_duplicate(hash_value: int, seen: list[int], max_distance: int = 6) -> bool:
    return any(hamming(hash_value, s) <= max_distance for s in seen)


def segment_split(timestamp_s: float, duration_s: float,
                  train_frac: float = 0.70, val_frac: float = 0.15,
                  segment_s: float = 60.0) -> str:
    """Assign a timestamp to train/val/test by contiguous time segments.

    The video is cut into segment_s blocks; blocks are assigned in order so
    the first ~70% of blocks are train, next ~15% val, last ~15% test, with
    a one-block gap dropped between splits (returns 'gap') to reduce
    near-duplicate leakage across boundaries.
    """
    if duration_s <= 0:
        return "train"
    n_blocks = max(1, int(duration_s // segment_s))
    block = min(int(timestamp_s // segment_s), n_blocks - 1)
    if n_blocks < 5:  # too short for gaps; still contiguous, never random
        frac = block / n_blocks
        return "train" if frac < train_frac else \
            "val" if frac < train_frac + val_frac else "test"
    usable = n_blocks - 2  # reserve one gap block after train and after val
    train_blocks = max(1, int(usable * train_frac))
    val_blocks = max(1, int(usable * val_frac))
    if block < train_blocks:
        return "train"
    if block == train_blocks:
        return "gap"
    if block < train_blocks + 1 + val_blocks:
        return "val"
    if block == train_blocks + 1 + val_blocks:
        return "gap"
    return "test"


def blur_score(gray) -> float:
    """Variance of Laplacian (higher = sharper). Accepts numpy array."""
    import cv2
    return float(cv2.Laplacian(gray, cv2.CV_64F).var())
