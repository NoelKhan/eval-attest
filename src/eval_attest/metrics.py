"""Metric values computed from per-item scores, so a verifier can compute them again."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

CONFIDENCE = 0.95
Z = 1.959963984540054  # two-sided 95% normal quantile


class MetricError(ValueError):
    pass


def wilson(successes: int, trials: int) -> tuple[float, float]:
    """95% Wilson score interval for a proportion."""
    p, z2 = successes / trials, Z * Z
    denominator = 1 + z2 / trials
    centre = p + z2 / (2 * trials)
    margin = Z * math.sqrt(p * (1 - p) / trials + z2 / (4 * trials * trials))
    # At 0 and at n the bound is exact; clamping avoids 0.9999999999999999.
    low = 0.0 if successes == 0 else (centre - margin) / denominator
    high = 1.0 if successes == trials else (centre + margin) / denominator
    return low, high


def _scores(items: Sequence[Mapping[str, Any]], name: str) -> list[float]:
    out = []
    for item in items:
        score = item["scores"].get(name)
        if isinstance(score, bool) or not isinstance(score, (int, float)):
            raise MetricError(f"item {item['id']} has no score for {name}")
        if not is_number(score):
            raise MetricError(f"item {item['id']}: {name} is not finite")
        out.append(score)
    return out


def is_number(value: Any) -> bool:
    """A finite number that fits a float. JSON integers have no upper bound."""
    try:
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
    except OverflowError:
        return False


def compute(items: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """One entry per score name. Every item must have every score.

    The kind follows from the scores, so nobody can relabel a metric to lose its interval:
    all 0 or 1 is a proportion, anything else is a mean.
    """
    if not items:
        raise MetricError("no items to score")
    if len({item["id"] for item in items}) != len(items):
        raise MetricError("duplicate item ids")
    names = sorted({name for item in items for name in item["scores"]})
    if not names:
        raise MetricError("the items have no scores")
    out = []
    for name in names:
        scores = _scores(items, name)
        n = len(scores)
        if all(s in (0, 1) for s in scores):
            k = int(sum(scores))
            low, high = wilson(k, n)
            interval = {"method": "wilson", "confidence": CONFIDENCE, "low": low, "high": high}
            counts = {"value": k / n, "successes": k, "trials": n, "interval": interval}
            out.append({"name": name, "kind": "proportion", **counts})
        else:
            try:
                total = math.fsum(scores)
            except OverflowError:
                raise MetricError(f"the scores for {name} are too large to add up") from None
            out.append({"name": name, "kind": "mean", "value": total / n, "trials": n})
    return out
