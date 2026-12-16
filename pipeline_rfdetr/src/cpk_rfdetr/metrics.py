"""Per-class evaluation + confusion reporting (pure stdlib).

Accuracy is always reported WITH abstention coverage: "85% on accepted" is
meaningless without knowing what fraction was accepted.
"""
from __future__ import annotations

from collections import Counter, defaultdict


def classification_report(y_true: list[str], y_pred: list[str | None],
                          labels: list[str] | None = None) -> dict:
    labels = labels or sorted(set(y_true) | {p for p in y_pred if p})
    confusion: dict[str, Counter] = defaultdict(Counter)
    accepted = correct = 0
    for t, p in zip(y_true, y_pred):
        confusion[t][p or "__abstain__"] += 1
        if p is not None:
            accepted += 1
            correct += int(p == t)
    per_class = {}
    for label in labels:
        tp = confusion[label][label]
        support = sum(confusion[label].values())
        predicted = sum(confusion[other][label] for other in confusion)
        precision = tp / predicted if predicted else 0.0
        recall = tp / support if support else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        per_class[label] = {"support": support, "precision": round(precision, 4),
                            "recall": round(recall, 4), "f1": round(f1, 4)}
    n = len(y_true)
    return {
        "n": n,
        "coverage": round(accepted / n, 4) if n else 0.0,
        "accuracy_accepted": round(correct / accepted, 4) if accepted else 0.0,
        "accuracy_overall_abstain_wrong": round(correct / n, 4) if n else 0.0,
        "per_class": per_class,
        "confusion": {t: dict(c) for t, c in sorted(confusion.items())},
        "top_confusions": [
            {"true": t, "pred": p, "count": c}
            for t, counter in confusion.items()
            for p, c in counter.most_common() if p != t and p != "__abstain__"
        ][:20],
    }


def plate_report(rows: list[dict]) -> dict:
    """rows: {true, pred, slice} -> exact-match by slice."""
    by_slice: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for r in rows:
        bucket = by_slice[r.get("slice", "all")]
        bucket[1] += 1
        bucket[0] += int((r.get("pred") or "") == r["true"])
    return {s: {"exact_match": round(c / n, 4) if n else 0.0, "n": n}
            for s, (c, n) in sorted(by_slice.items())}
