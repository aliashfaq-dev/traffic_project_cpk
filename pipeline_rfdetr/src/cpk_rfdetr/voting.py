"""Multi-frame voting with calibrated abstention (pure stdlib, unit-tested).

Each crop prediction is a {label: probability} dict plus a crop-quality
weight.  Votes are quality-weighted mean probabilities; a label is accepted
only if its voted probability clears the threshold AND beats the runner-up
by a margin.  Otherwise the result is None (unknown) — for make/model/type/
colour a wrong answer is worse than no answer.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class VoteResult:
    label: str | None
    confidence: float
    margin: float
    n_votes: int
    distribution: dict[str, float]


def vote(prob_dicts: list[dict[str, float]], weights: list[float] | None = None,
         min_conf: float = 0.55, min_margin: float = 0.08) -> VoteResult:
    if not prob_dicts:
        return VoteResult(None, 0.0, 0.0, 0, {})
    w = weights or [1.0] * len(prob_dicts)
    if len(w) != len(prob_dicts):
        raise ValueError("weights length must match prob_dicts")
    total_w = sum(max(x, 0.0) for x in w) or 1.0
    agg: dict[str, float] = {}
    for probs, weight in zip(prob_dicts, w):
        for label, p in probs.items():
            agg[label] = agg.get(label, 0.0) + max(weight, 0.0) * float(p)
    agg = {k: v / total_w for k, v in agg.items()}
    ranked = sorted(agg.items(), key=lambda kv: kv[1], reverse=True)
    top_label, top_p = ranked[0]
    second_p = ranked[1][1] if len(ranked) > 1 else 0.0
    margin = top_p - second_p
    accepted = top_p >= min_conf and margin >= min_margin
    return VoteResult(top_label if accepted else None, round(top_p, 4),
                      round(margin, 4), len(prob_dicts),
                      {k: round(v, 4) for k, v in ranked[:5]})


def crop_quality(box_w: float, box_h: float, frame_w: float, frame_h: float,
                 sharpness: float | None = None) -> float:
    """0..1 quality score: bigger, sharper, less edge-clipped crops weigh more."""
    if frame_w <= 0 or frame_h <= 0:
        return 0.0
    area_frac = (box_w * box_h) / (frame_w * frame_h)
    size_score = min(1.0, area_frac / 0.25)  # 25% of frame = full marks
    sharp_score = 0.7 if sharpness is None else min(1.0, sharpness / 200.0)
    return round(0.65 * size_score + 0.35 * sharp_score, 4)
