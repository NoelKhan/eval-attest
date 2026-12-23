"""The in-toto statement: what gets signed. docs/predicate.md documents every field."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from typing import Any

from . import __version__, canonical, metrics
from .manifest import ALGORITHM

STATEMENT_TYPE = "https://in-toto.io/Statement/v1"
PREDICATE_TYPE = "https://github.com/NoelKhan/eval-attest/predicate/eval-result/v0.1"
SUBJECT = "results.jsonl"
NONE = "none"

# Fields that nothing outside the statement can confirm: the signer's word only.
SELF_ASSERTED = (
    "predicate.evaluator",
    "predicate.attestor",
    "predicate.environment",
    "predicate.startedOn",
    "predicate.finishedOn",
    "predicate.dataset.name",
    "predicate.model.name",
)


class StatementError(ValueError):
    pass


def parse_results(data: bytes) -> list[dict[str, Any]]:
    """Per-item results: JSON Lines of {"id": ..., "scores": {metric: number}, ...}."""
    items = []
    for number, line in enumerate(data.removesuffix(b"\n").split(b"\n"), 1):
        try:
            item = canonical.loads(line)
        except ValueError as e:
            raise StatementError(f"results line {number}: {str(e)[:80]}") from None
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("id"), str)
            or not isinstance(item.get("scores"), dict)
        ):
            raise StatementError(f"results line {number} needs a text id and scores")
        items.append(item)
    if not items:
        raise StatementError("results are empty")
    return items


def build_statement(
    *,
    evaluator: Mapping[str, str],
    dataset_name: str,
    manifest: Mapping[str, Any],
    model: Mapping[str, str] | None,
    prompt: bytes | None,
    config: bytes,
    code: Mapping[str, Any],
    results: bytes,
    environment: Mapping[str, str],
    started_on: str,
    finished_on: str,
) -> dict[str, Any]:
    items = parse_results(results)
    return {
        "_type": STATEMENT_TYPE,
        "subject": [{"name": SUBJECT, "digest": {"sha256": canonical.sha256(results)}}],
        "predicateType": PREDICATE_TYPE,
        "predicate": {
            "evaluator": dict(evaluator),
            "attestor": {"name": "eval-attest", "version": __version__},
            "dataset": {
                "name": dataset_name,
                "algorithm": manifest["algorithm"],
                "merkleRoot": manifest["root"],
                "fileCount": manifest["fileCount"],
                "totalBytes": manifest["totalBytes"],
            },
            "model": dict(model) if model else NONE,
            "prompt": {"sha256": canonical.sha256(prompt)} if prompt is not None else NONE,
            "config": {"sha256": canonical.sha256(config)},
            "code": dict(code),
            "metrics": metrics.compute(items),
            "results": {"count": len(items)},
            "environment": dict(environment),
            "startedOn": started_on,
            "finishedOn": finished_on,
        },
    }


# Characters that Python calls printable but that show nothing, so two labels could look the same.
_INVISIBLE = re.compile(
    "[\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180f\u2800\u3164\ufe00-\ufe0f\uffa0\U000e0100-\U000e01ef]"
)


def _label(v: Any) -> bool:
    """Text for people that shows as what it is: no control or invisible characters, no stray spaces."""
    return isinstance(v, str) and v.isprintable() and not _INVISIBLE.search(v) and v == " ".join(v.split())


def _is(kind: type) -> Any:
    return lambda v: isinstance(v, kind)


def _count(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and 0 <= v < 2**63


def _hex(length: int) -> Any:
    return lambda v: isinstance(v, str) and re.fullmatch(f"[0-9a-f]{{{length}}}", v) is not None


def _equals(want: Any) -> Any:
    return lambda v: v == want


def _none_or(shape: Any) -> Any:
    return lambda v: v == NONE or not _problems(v, shape, "")


_INTERVAL = {
    "method": _equals("wilson"),
    "confidence": _equals(metrics.CONFIDENCE),
    "low": metrics.is_number,
    "high": metrics.is_number,
}
_METRIC = {
    "name": _label,
    "kind": lambda v: v in ("proportion", "mean"),
    "value": metrics.is_number,
    "trials": _count,
}
_SHAPE = {
    "_type": _equals(STATEMENT_TYPE),
    "predicateType": _equals(PREDICATE_TYPE),
    "predicate": {
        "evaluator": {"name": _label, "version": _label},
        "attestor": {"name": _label, "version": _label},
        "dataset": {
            "name": _label,
            "algorithm": _equals(ALGORITHM),
            "merkleRoot": _hex(64),
            "fileCount": _count,
            "totalBytes": _count,
        },
        "model": _none_or({"name": _label, "sha256": _hex(64)}),
        "prompt": _none_or({"sha256": _hex(64)}),
        "config": {"sha256": _hex(64)},
        "code": {"commit": _hex(40), "tree": _hex(40), "path": _is(str), "dirty": _is(bool)},
        "metrics": lambda v: isinstance(v, list) and len(v) > 0,
        "results": {"count": _count},
        "environment": _is(dict),
        "startedOn": _label,
        "finishedOn": _label,
    },
}


def _problems(value: Any, shape: Any, where: str) -> list[str]:
    if callable(shape):
        return [] if shape(value) else [f"{where} is missing or not valid"]
    if not isinstance(value, dict):
        return [f"{where or 'statement'} is not an object"]
    return [p for key, sub in shape.items() for p in _problems(value.get(key), sub, f"{where}.{key}".lstrip("."))]


def problems(statement: Any) -> list[str]:
    """Why this is not a v0.1 eval-result statement. Unknown extra fields are allowed, as in-toto asks."""
    found = _problems(statement, _SHAPE, "")
    if found:
        return found
    subject = statement.get("subject")
    if not isinstance(subject, list) or len(subject) != 1 or not isinstance(subject[0], dict):
        return ["subject must be exactly one entry"]
    found = _problems(subject[0], {"name": _equals(SUBJECT), "digest": {"sha256": _hex(64)}}, "subject")
    names = []
    for i, metric in enumerate(statement["predicate"]["metrics"]):
        where = f"metrics.{i}"
        shape = dict(_METRIC)
        if isinstance(metric, dict) and metric.get("kind") == "proportion":
            shape |= {"successes": _count, "interval": _INTERVAL}
        found += _problems(metric, shape, where)
        if isinstance(metric, dict) and metric.get("kind") == "mean":
            # Nothing recomputes these for a mean, so a reader could take a false one for a checked one.
            found += [
                f"{where}.{field} is only for a proportion" for field in ("successes", "interval") if field in metric
            ]
        names.append(metric.get("name") if isinstance(metric, dict) else None)
    # One accented letter can be written as one character or two, and both look the same on the card.
    if not found and len({unicodedata.normalize("NFC", name) for name in names}) != len(names):
        found.append("two metrics share a name")
    return found
