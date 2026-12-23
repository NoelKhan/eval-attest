"""The folder `run` writes and `sign` signs.

statement.json, results.jsonl, manifest.json and config.json. Only the signed
attestation, the card and the public key are meant to be published: the results
and the manifest are as private as the dataset.
"""

from __future__ import annotations

import json
import tempfile
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from . import canonical, code, dsse, evaluators, manifest
from .evaluators import lra
from .statement import build_statement
from .verify import Check, Evidence, contradictions, verify


class BundleError(ValueError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _pretty(value: Any) -> str:
    return json.dumps(value, indent=2, ensure_ascii=False) + "\n"


def run_lra(
    tool: Path,
    out: Path,
    *,
    corpus: Path | None = None,
    cases: Path | None = None,
    k: int = 5,
    name: str | None = None,
    allow_dirty: bool = False,
) -> Path:
    if out.exists() and any(out.iterdir()):
        raise BundleError(f"{out} is not empty; every run gets its own folder")
    described = code.describe(tool)
    if described["dirty"] and not allow_dirty:
        raise BundleError(f"{tool} has uncommitted changes, so no commit describes it (--allow-dirty records that)")
    parts = lra.dataset(tool, corpus, cases)
    before, started = manifest.build(parts), _now()
    with tempfile.TemporaryDirectory(prefix="eval-attest-code-") as tmp:
        # A clean checkout runs from a fresh copy of its commit, so what is attested is what runs.
        source = None if described["dirty"] else code.export(tool, Path(tmp) / "code") / "src"
        result = lra.evaluate(tool, corpus, cases, k, source)
    result.dataset_name = name or result.dataset_name
    finished = _now()
    if manifest.build(parts) != before or code.describe(tool) != described:
        raise BundleError("the dataset or the code changed while the evaluation ran")
    return write(result, out, before, described, started, finished)


def write(
    result: evaluators.Run,
    out: Path,
    listing: Mapping[str, Any],
    described: Mapping[str, Any],
    started: str,
    finished: str,
) -> Path:
    results = b"".join(canonical.dumps(item) + b"\n" for item in result.items)
    config = _pretty(result.config).encode()
    statement = build_statement(
        evaluator=result.evaluator,
        dataset_name=result.dataset_name,
        manifest=listing,
        model=None,
        prompt=None,
        config=config,
        code=described,
        results=results,
        environment=result.environment,
        started_on=started,
        finished_on=finished,
    )
    out.mkdir(parents=True, exist_ok=True)
    (out / "results.jsonl").write_bytes(results)
    (out / "config.json").write_bytes(config)
    (out / "manifest.json").write_text(_pretty(listing), encoding="utf-8")
    (out / "statement.json").write_text(_pretty(statement), encoding="utf-8")
    return out / "statement.json"


def sign(folder: Path, private: Ed25519PrivateKey) -> tuple[Path, list[Check]]:
    """Sign the bundle's statement, unless the files beside it contradict it."""
    try:
        statement = canonical.loads((folder / "statement.json").read_bytes())
    except (OSError, ValueError):
        raise BundleError(f"no readable statement.json in {folder}") from None
    envelope = dsse.sign(canonical.dumps(statement), private)
    evidence = Evidence(results=folder / "results.jsonl", config=folder / "config.json")
    if (folder / "manifest.json").is_file():
        listing = canonical.loads((folder / "manifest.json").read_bytes())
        if not isinstance(listing, dict):
            raise BundleError(f"manifest.json in {folder} is not a manifest")
        evidence.manifest = listing
    failures = contradictions(verify(envelope, private.public_key(), evidence))
    path = folder / "attestation.json"
    if not failures:
        path.write_text(_pretty(envelope), encoding="utf-8")
    return path, failures
