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


def compute(items: Sequence[Mapping[str, Any]], kinds: Mapping[str, str]) -> list[dict[str, Any]]:
    """One entry per metric in `kinds`, which maps a score name to "proportion" or "mean"."""
    if not items:
        raise MetricError("no items to score")
    ids = [item.get("id") for item in items]
    if len(set(ids)) != len(ids):
        raise MetricError("duplicate item ids")
    out = []
    for name, kind in kinds.items():
        scores = []
        for item in items:
            score = item.get("scores", {}).get(name)
            if isinstance(score, bool) or not isinstance(score, (int, float)):
                raise MetricError(f"item {item.get('id')} has no score for {name}")
            if not math.isfinite(score):
                raise MetricError(f"item {item.get('id')}: {name} is not finite")
            scores.append(score)
        entry: dict[str, Any] = {"name": name, "kind": kind, "value": math.fsum(scores) / len(scores)}
        if kind == "proportion":
            if any(s not in (0, 1) for s in scores):
                raise MetricError(f"{name} is a proportion, so every score must be 0 or 1")
            low, high = wilson(int(sum(scores)), len(scores))
            entry["successes"] = int(sum(scores))
            entry["interval"] = {"method": "wilson", "confidence": CONFIDENCE, "low": low, "high": high}
        elif kind != "mean":
            raise MetricError(f"unknown metric kind: {kind}")
        entry["trials"] = len(scores)
        out.append(entry)
    return out
