"""Command line: eval-attest keygen | run | sign | card | verify.

Exit codes: 0 fine, 1 verification failed, 2 bad usage or missing files.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from . import __version__, bundle, canonical, card, keys
from .verify import CLAIM, FAIL, SKIP, Check, Evidence, contradictions, verify


class UsageError(ValueError):
    pass


def _json(path: Path) -> Any:
    try:
        return canonical.loads(path.read_bytes())
    except OSError as e:
        raise UsageError(f"can't read {path}: {e.strerror}") from None
    except ValueError as e:
        raise UsageError(f"{path} is not valid JSON: {str(e)[:80]}") from None


def _manifest(path: Path) -> dict[str, Any]:
    listing = _json(path)
    if not isinstance(listing, dict):  # null would otherwise count as "not given"
        raise UsageError(f"{path} is not a manifest")
    return listing


def _parts(values: list[str] | None) -> dict[str, Path] | None:
    if not values:
        return None
    parts = {}
    for value in values:
        name, sep, path = value.partition("=")
        if not (name and sep and path):
            raise UsageError(f"--dataset needs name=path, got {value!r}")
        if name in parts:
            raise UsageError(f"--dataset {name}= was given twice")
        parts[name] = Path(path)
    return parts


def _print_checks(checks: list[Check]) -> None:
    label = {"pass": "ok", "fail": "FAIL", "skip": "--", "claim": "says"}
    for c in checks:
        print(f"{label[c.status]:<5} {c.name:<10} {card.plain(c.detail)}")


def cmd_keygen(args: argparse.Namespace) -> int:
    public = keys.generate(args.path)
    print(f"private key: {args.path} (mode 600, unencrypted: keep it out of git and backups you share)")
    print(f"public key:  {public}")
    print(f"key id:      {keys.key_id(keys.load_public(public))}")
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    path = bundle.run_lra(
        args.lra,
        args.out,
        corpus=args.corpus,
        cases=args.cases,
        k=args.k,
        name=args.name,
        allow_dirty=args.allow_dirty,
    )
    for m in _json(path)["predicate"]["metrics"]:
        print(f"{m['name']:<8} {m['value']:.3f}")
    print(f"unsigned statement: {path}")
    return 0


def cmd_sign(args: argparse.Namespace) -> int:
    path, failures = bundle.sign(args.bundle, keys.load_private(args.key))
    if failures:
        _print_checks(failures)
        print("not signed: the bundle contradicts itself", file=sys.stderr)
        return 1
    print(f"signed: {path}")
    return 0


def cmd_card(args: argparse.Namespace) -> int:
    envelope, public = _json(args.attestation), keys.load_public(args.key)
    failures = contradictions(verify(envelope, public, Evidence()))
    if failures:
        _print_checks(failures)
        return 1
    text = card.render_envelope(envelope, public)
    if args.out:
        args.out.write_text(text, encoding="utf-8")
    else:
        print(text, end="")
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    evidence = Evidence(
        dataset=_parts(args.dataset),
        manifest=_manifest(args.manifest) if args.manifest else None,
        results=args.results,
        config=args.config,
        prompt=args.prompt,
        model_sha256=args.model_sha256,
        code=args.code,
        card=args.card,
    )
    checks = verify(_json(args.attestation), keys.load_public(args.key), evidence)
    failures = [c.name for c in checks if c.status == FAIL]
    skipped = [c.name for c in checks if c.status == SKIP]
    claims = [c.name for c in checks if c.status == CLAIM]
    good = not failures and not (args.strict and skipped)
    if args.json:
        rows = [vars(c) for c in checks]
        report = {"verified": good, "failed": failures, "notChecked": skipped, "signersWord": claims, "checks": rows}
        print(json.dumps(report, indent=2))
        return 0 if good else 1
    _print_checks(checks)
    if claims:
        print(f"the signer's word only: {', '.join(claims)}")
    if skipped:
        print(f"not checked: {', '.join(skipped)}")
    if failures:
        print(f"NOT VERIFIED: {', '.join(failures)} failed")
    elif not good:
        print("NOT VERIFIED: --strict needs every check to run")
    else:
        print("verified" + (", except for what was not checked" if skipped else ""))
    return 0 if good else 1


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="eval-attest", description="Signed, checkable evaluation results.")
    p.add_argument("--version", action="version", version=f"eval-attest {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("keygen", help="make an ed25519 key pair")
    s.add_argument("path", type=Path, help="private key file; the public key goes to PATH.pub")
    s.set_defaults(func=cmd_keygen)

    s = sub.add_parser("run", help="run an evaluation and write an unsigned bundle")
    s.add_argument("evaluator", choices=["lra-bm25"])
    s.add_argument("--lra", type=Path, required=True, help="a local-repo-assistant checkout")
    s.add_argument("--out", type=Path, required=True, help="new folder for the bundle")
    s.add_argument("--corpus", type=Path, help="folder to index (default: lra's greenhouse sample)")
    s.add_argument("--cases", type=Path, help="JSONL test set (default: lra's greenhouse questions)")
    s.add_argument("-k", type=int, default=5)
    s.add_argument("--name", help="dataset name to publish (default: the corpus folder's name)")
    s.add_argument("--allow-dirty", action="store_true", help="run uncommitted code; the attestation says so")
    s.set_defaults(func=cmd_run)

    s = sub.add_parser("sign", help="sign a bundle's statement")
    s.add_argument("bundle", type=Path)
    s.add_argument("--key", type=Path, required=True, help="private key")
    s.set_defaults(func=cmd_sign)

    s = sub.add_parser("card", help="render the result card from a signed attestation")
    s.add_argument("attestation", type=Path)
    s.add_argument("--key", type=Path, required=True, help="trusted public key")
    s.add_argument("--out", type=Path)
    s.set_defaults(func=cmd_card)

    s = sub.add_parser("verify", help="check an attestation against a trusted key and your evidence")
    s.add_argument("attestation", type=Path)
    s.add_argument("--key", type=Path, required=True, help="trusted public key, from somewhere you trust")
    s.add_argument("--dataset", action="append", metavar="NAME=PATH", help="one part of the dataset; repeat per part")
    s.add_argument("--manifest", type=Path, help="names the files that changed when the dataset check fails")
    s.add_argument("--results", type=Path, help="per-item results; the metrics are computed again from them")
    s.add_argument("--config", type=Path)
    s.add_argument("--prompt", type=Path)
    s.add_argument("--model-sha256")
    s.add_argument("--code", type=Path, help="git checkout of the evaluated folder")
    s.add_argument("--card", type=Path, help="published result card")
    s.add_argument("--strict", action="store_true", help="fail if any check could not run")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_verify)
    return p


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        return args.func(args)
    except (ValueError, OSError) as e:
        print(f"eval-attest: {card.plain(str(e))}", file=sys.stderr)
        return 2
