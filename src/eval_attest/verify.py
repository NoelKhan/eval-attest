"""Check an attestation against a trusted key and whatever evidence the verifier has.

Every check ends as pass, fail, skip or claim. A skip means "not checked", and says why.
A claim is something no evidence could confirm, such as "no model was used".
Nothing in the statement is read before the signature holds.
"""

from __future__ import annotations

import difflib
import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from . import canonical, card, code, dsse, keys, manifest, metrics, statement
from .statement import NONE

PASS, FAIL, SKIP, CLAIM = "pass", "fail", "skip", "claim"


@dataclass
class Check:
    name: str
    status: str
    detail: str


@dataclass
class Evidence:
    dataset: Mapping[str, Path] | None = None
    manifest: Mapping[str, Any] | None = None
    results: Path | None = None
    config: Path | None = None
    prompt: Path | None = None
    model_sha256: str | None = None
    code: Path | None = None
    card: Path | None = None


class _Failed(Exception):
    pass


class _Skipped(Exception):
    pass


class _Claimed(Exception):
    pass


def contradictions(checks: list[Check]) -> list[Check]:
    """Failures that make a statement wrong. Uncommitted code is a true statement that `verify` rejects."""
    return [c for c in checks if c.status == FAIL and c.name != "code"]


def _same(what: str, got: Any, attested: Any) -> None:
    if got != attested:
        raise _Failed(f"{what} is {got}, the attestation says {attested}")


def _close(a: float, b: float) -> bool:
    return math.isclose(a, b, rel_tol=0, abs_tol=1e-12)


def _statement(st: Any) -> str:
    found = statement.problems(st)
    if found:
        raise _Failed("; ".join(found))
    return st["predicateType"]


def _intervals(p: Mapping[str, Any]) -> str:
    """Counts, value and interval of each proportion must agree with each other. Needs no evidence."""
    checked = 0
    for m in p["metrics"]:
        if m["kind"] != "proportion":
            continue
        k, n = m["successes"], m["trials"]
        if not 0 <= k <= n or n == 0 or not _close(m["value"], k / n):
            raise _Failed(f"{m['name']} is {m['value']}, but {k}/{n} successes were stated")
        low, high = metrics.wilson(k, n)
        if not (_close(m["interval"]["low"], low) and _close(m["interval"]["high"], high)):
            raise _Failed(f"{m['name']}: the Wilson interval for {k}/{n} is {low:.4f} to {high:.4f}")
        checked += 1
    return f"{checked} proportions agree with their counts and Wilson intervals"


def _dataset(p: Mapping[str, Any], ev: Evidence) -> str:
    want = p["dataset"]
    if ev.manifest is not None:
        try:
            files = ev.manifest["files"]
            listed, size = manifest.root_of(files), sum(f["size"] for f in files)
            {f["path"] for f in files}
        except (KeyError, TypeError, ValueError):
            raise _Failed("the manifest is not readable") from None
        _same("the manifest's root", listed, want["merkleRoot"])
        _same("the manifest's file count", len(files), want["fileCount"])
        _same("the manifest's total size", size, want["totalBytes"])
    if ev.dataset is None:
        raise _Skipped("no --dataset given")
    got = manifest.build(ev.dataset)
    if got["root"] != want["merkleRoot"]:
        changes = manifest.diff(ev.manifest, got) if ev.manifest is not None else []
        names = f" ({', '.join(changes[:5])}{', ...' if len(changes) > 5 else ''})" if changes else ""
        raise _Failed(f"the dataset's Merkle root is {got['root']}, the attestation says {want['merkleRoot']}{names}")
    _same("the file count", got["fileCount"], want["fileCount"])
    _same("the total size", got["totalBytes"], want["totalBytes"])
    return f"{got['fileCount']} files, {got['totalBytes']} bytes, root {got['root'][:16]}..."


def _results(st: Mapping[str, Any], data: bytes) -> str:
    _same("the results' SHA-256", canonical.sha256(data), st["subject"][0]["digest"]["sha256"])
    count = len(statement.parse_results(data))
    _same("the item count", count, st["predicate"]["results"]["count"])
    return f"{count} items"


def _metrics(p: Mapping[str, Any], data: bytes) -> str:
    found = {m["name"]: m for m in metrics.compute(statement.parse_results(data))}
    stated = {m["name"]: m for m in p["metrics"]}
    if extra := sorted(found.keys() - stated.keys()):
        raise _Failed(f"the results also score {', '.join(extra)}, which the attestation leaves out")
    if missing := sorted(stated.keys() - found.keys()):
        raise _Failed(f"the results do not score {', '.join(missing)}")
    for m in found.values():
        want = stated[m["name"]]
        _same(f"{m['name']}'s kind, going by its scores,", m["kind"], want["kind"])
        for field in ("value", "trials", "successes"):
            if field in m and not _close(m[field], want[field]):
                raise _Failed(f"{m['name']} {field} recomputes to {m[field]}, the attestation says {want[field]}")
    return f"{len(stated)} metrics recomputed from the per-item results"


def _file_hash(p: Mapping[str, Any], name: str, path: Path | None) -> str:
    if p[name] == NONE:
        if path is not None:
            raise _Failed(f"a {name} was given, but the attestation says none was used")
        raise _Claimed("the signer says none was used; nothing can confirm that")
    if path is None:
        raise _Skipped(f"no --{name} given")
    _same(f"the {name}'s SHA-256", canonical.sha256(path.read_bytes()), p[name]["sha256"])
    return f"SHA-256 {p[name]['sha256'][:16]}..."


def _model(p: Mapping[str, Any], digest: str | None) -> str:
    if p["model"] == NONE:
        if digest is not None:
            raise _Failed("a model digest was given, but the attestation says none was used")
        raise _Claimed("the signer says none was used; nothing can confirm that")
    if digest is None:
        raise _Skipped("no --model-sha256 given")
    _same("the model's SHA-256", digest.removeprefix("sha256:").lower(), p["model"]["sha256"])
    return f"{p['model']['name']}, SHA-256 {p['model']['sha256'][:16]}..."


def _code(p: Mapping[str, Any], folder: Path | None) -> str:
    if p["code"]["dirty"]:
        raise _Failed("the evaluation ran on uncommitted changes, so no commit describes its code")
    if folder is None:
        raise _Skipped("no --code given")
    got = code.describe(folder)
    if got["dirty"]:
        raise _Failed(f"{folder} has uncommitted changes")
    _same("the code's git tree", got["tree"], p["code"]["tree"])
    return f"tree {got['tree'][:12]}"


def _commit(p: Mapping[str, Any], folder: Path | None) -> str:
    if folder is None:
        raise _Skipped("no --code given")
    want = p["code"]
    try:
        code.git(folder, "cat-file", "-e", f"{want['commit']}^{{commit}}")
    except code.CodeError:
        raise _Failed(f"commit {want['commit']} is not in this clone") from None
    try:
        tree = code.git(folder, "rev-parse", "--verify", "--quiet", f"{want['commit']}:{want['path']}")
    except code.CodeError:
        raise _Failed(f"commit {want['commit'][:12]} has no folder {want['path']!r}") from None
    _same(f"the tree at commit {want['commit'][:12]}", tree, want["tree"])
    return f"commit {want['commit'][:12]} holds that tree"


def _card(st: Mapping[str, Any], key_id: str, path: Path | None) -> str:
    if path is None:
        raise _Skipped("no --card given")
    # split, not splitlines: that also breaks on characters Markdown doesn't, which could hide a row.
    want, got = card.render(st, key_id).split("\n"), path.read_text(encoding="utf-8").split("\n")
    if got != want:
        changed = [d for d in difflib.ndiff(want, got) if d[0] == "+"] or ["a line is missing"]
        raise _Failed(f"the card differs from the attestation, first at: {changed[0].removeprefix('+ ')}")
    return "the card matches the attestation line for line"


def _open(envelope: Any, trusted: Ed25519PublicKey) -> tuple[list[Check], bytes | None]:
    """The key and signature checks, and the payload only if both hold."""
    key_ok = Check("key", PASS, f"the trusted key {keys.key_id(trusted)[:16]}...")
    try:
        payload = dsse.verify(envelope, trusted)
    except dsse.KeyMismatch as e:
        return [Check("key", FAIL, str(e)), Check("signature", SKIP, "not signed by the trusted key")], None
    except dsse.SignatureError as e:
        return [Check("key", SKIP, "no signature by the trusted key held"), Check("signature", FAIL, str(e))], None
    return [key_ok, Check("signature", PASS, "ed25519 over the DSSE payload")], payload


def _run(name: str, check: Callable[[], str]) -> Check:
    try:
        return Check(name, PASS, check())
    except _Skipped as e:
        return Check(name, SKIP, str(e))
    except _Claimed as e:
        return Check(name, CLAIM, str(e))
    except (_Failed, OSError, ValueError) as e:  # evidence that can't be read is a failure, not a skip
        return Check(name, FAIL, str(e))


def _with_results(path: Path | None, check: Callable[[bytes], str]) -> str:
    if path is None:
        raise _Skipped("no --results given")
    return check(path.read_bytes())


def _parse(payload: bytes | None) -> Any:
    try:
        return canonical.loads(payload or b"")
    except ValueError:
        return None


def verify(envelope: Any, trusted: Ed25519PublicKey, evidence: Evidence) -> list[Check]:
    checks, payload = _open(envelope, trusted)
    st = _parse(payload)
    p: Any = st["predicate"] if not statement.problems(st) else {}
    todo: dict[str, Callable[[], str]] = {
        "statement": lambda: _statement(st),
        "intervals": lambda: _intervals(p),
        "dataset": lambda: _dataset(p, evidence),
        "results": lambda: _with_results(evidence.results, lambda data: _results(st, data)),
        "metrics": lambda: _with_results(evidence.results, lambda data: _metrics(p, data)),
        "config": lambda: _file_hash(p, "config", evidence.config),
        "prompt": lambda: _file_hash(p, "prompt", evidence.prompt),
        "model": lambda: _model(p, evidence.model_sha256),
        "code": lambda: _code(p, evidence.code),
        "commit": lambda: _commit(p, evidence.code),
        "card": lambda: _card(st, keys.key_id(trusted), evidence.card),
    }
    stop = "the signature did not hold" if payload is None else ""
    for name, check in todo.items():
        checks.append(Check(name, SKIP, stop) if stop else _run(name, check))
        if name == "statement" and checks[-1].status == FAIL:
            stop = "the statement is not valid"
    return checks
