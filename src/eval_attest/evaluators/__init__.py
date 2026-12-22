"""Wrappers around existing evaluations. Each returns a `Run`; everything after that is the same for all."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


class EvaluatorError(ValueError):
    pass


@dataclass
class Run:
    evaluator: dict[str, str]
    dataset_name: str
    items: list[dict[str, Any]]  # {"id": ..., "scores": {...}, ...}, one per question
    kinds: dict[str, str]  # score name -> "proportion" or "mean"
    config: dict[str, Any]
    environment: dict[str, str]
    reported: dict[str, float]  # the totals the evaluator printed itself
