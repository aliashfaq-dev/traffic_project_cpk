"""Plate text normalisation + multi-frame weighted voting.

Sindh format prior is applied SOFTLY: LLL-DDD (new Ajrak + legacy) gets a
small bonus, other Pakistani formats (2-4 letters, 2-4 digits, other
provinces) remain possible.  Below threshold the plate is reported as
detected_unreadable / plate_unreadable instead of guessing.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

_SINDH = re.compile(r"^[A-Z]{3}[0-9]{3}$")
_PK_GENERAL = re.compile(r"^[A-Z]{2,4}[0-9]{2,4}$")
# Sindh serials avoid I/O/U; common OCR confusions corrected only in the
# letter block of a Sindh-shaped read.
_LETTER_FIX = {"0": "O", "1": "I", "8": "B", "5": "S", "2": "Z"}
_DIGIT_FIX = {"O": "0", "I": "1", "B": "8", "S": "5", "Z": "2", "G": "6"}


def normalize_plate(raw: str | None) -> str:
    if not raw:
        return ""
    return re.sub(r"[^A-Z0-9]", "", raw.upper())


def sindh_correct(text: str) -> str:
    """Fix letter/digit confusions when the read is Sindh-shaped (6 chars)."""
    if len(text) != 6:
        return text
    letters = "".join(_LETTER_FIX.get(c, c) for c in text[:3])
    digits = "".join(_DIGIT_FIX.get(c, c) for c in text[3:])
    if letters.isalpha() and digits.isdigit():
        return letters + digits
    return text


def format_bonus(text: str) -> float:
    if _SINDH.match(text):
        return 0.08
    if _PK_GENERAL.match(text):
        return 0.03
    return -0.10


@dataclass
class PlateCandidate:
    text: str
    confidence: float          # mean char probability from OCR
    plate_width_px: int = 0
    detector_conf: float = 0.0


@dataclass
class PlateVote:
    plate: str | None          # formatted AAA-123, or None = unreadable
    confidence: float
    status: str                # read | detected_unreadable | no_plate_found | not_assessable
    candidates: list[dict] = field(default_factory=list)


def format_plate(text: str) -> str:
    if _SINDH.match(text):
        return f"{text[:3]}-{text[3:]}"
    m = re.match(r"^([A-Z]+)([0-9]+)$", text)
    return f"{m.group(1)}-{m.group(2)}" if m else text


def vote_plate(candidates: list[PlateCandidate], min_conf: float = 0.55,
               min_width_px: int = 60, plate_detected: bool = False,
               assessable: bool = True) -> PlateVote:
    raw = [{"text": c.text, "confidence": round(c.confidence, 4),
            "plate_width_px": c.plate_width_px,
            "detector_conf": round(c.detector_conf, 4)} for c in candidates]
    if not assessable:
        return PlateVote(None, 0.0, "not_assessable", raw)
    usable = []
    for c in candidates:
        text = sindh_correct(normalize_plate(c.text))
        if len(text) < 4 or c.plate_width_px < min_width_px:
            continue
        width_weight = min(1.0, c.plate_width_px / 120.0)
        score = c.confidence * (0.6 + 0.4 * width_weight) + format_bonus(text)
        usable.append((text, score, c.confidence))
    if not usable:
        status = "detected_unreadable" if (plate_detected or candidates) else "no_plate_found"
        return PlateVote(None, 0.0, status, raw)
    agg: dict[str, list[float]] = {}
    for text, score, conf in usable:
        agg.setdefault(text, []).append(score)
    # Repeated agreeing reads across frames beat one lucky read.
    ranked = sorted(agg.items(),
                    key=lambda kv: (len(kv[1]), sum(kv[1]) / len(kv[1])),
                    reverse=True)
    best_text, scores = ranked[0]
    confidence = round(min(0.99, sum(scores) / len(scores)), 4)
    if confidence < min_conf:
        return PlateVote(None, confidence, "detected_unreadable", raw)
    return PlateVote(format_plate(best_text), confidence, "read", raw)
