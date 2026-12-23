"""The result card: a page made only from the signed statement, so it can be compared line for line."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from . import canonical, dsse, keys
from .statement import NONE

LIMITS = """## What this does not prove

The signature shows that the key holder stated these values, and that nobody changed them since.
It does not prove:

- that the labels are honest or correct;
- that the dataset is representative of anything beyond itself;
- that this was the only run, or that the best one was not picked;
- that the evaluation really ran as stated, unless you repeat it on the same data.

The intervals cover sampling error only, and assume the items are independent.
"""


def plain(text: str) -> str:
    """Text that can't write escape codes or extra lines to a terminal."""
    return "".join(c if c.isprintable() else c.encode("unicode_escape").decode() for c in text)


def _text(value: Any) -> str:
    """One line of plain text: no new lines, control codes, HTML, tables or links from the statement."""
    flat = plain(" ".join(str(value).split()))
    return re.sub(r"([\\`*_\[\]<>|#])", r"\\\1", flat).replace("\\<", "&lt;").replace("\\>", "&gt;")


def _metric_row(m: Mapping[str, Any]) -> str:
    if m["kind"] == "proportion":
        basis, interval = (
            f"{m['successes']}/{m['trials']}",
            f"{m['interval']['low']:.3f} to {m['interval']['high']:.3f}",
        )
    else:
        basis, interval = f"mean of {m['trials']}", "not a proportion"
    return f"| {_text(m['name'])} | {m['value']:.3f} | {basis} | {interval} |"


def render(statement: Mapping[str, Any], key_id: str) -> str:
    p = statement["predicate"]
    model = (
        "none (no model was used)" if p["model"] == NONE else f"{_text(p['model']['name'])}, `{p['model']['sha256']}`"
    )
    prompt = "none" if p["prompt"] == NONE else f"`{p['prompt']['sha256']}`"
    dirty = " **with uncommitted changes**" if p["code"]["dirty"] else ""
    rows = "\n".join(_metric_row(m) for m in p["metrics"])
    return f"""# Evaluation result: {_text(p["dataset"]["name"])}

| metric | value | basis | 95% Wilson interval |
| --- | --- | --- | --- |
{rows}

| bound to | value |
| --- | --- |
| evaluator | {_text(p["evaluator"]["name"])} {_text(p["evaluator"]["version"])} |
| dataset Merkle root | `{p["dataset"]["merkleRoot"]}` |
| dataset size | {p["dataset"]["fileCount"]} files, {p["dataset"]["totalBytes"]} bytes |
| model | {model} |
| prompt SHA-256 | {prompt} |
| config SHA-256 | `{p["config"]["sha256"]}` |
| code commit | `{p["code"]["commit"]}`{dirty} |
| code tree | `{p["code"]["tree"]}` |
| per-item results SHA-256 | `{statement["subject"][0]["digest"]["sha256"]}` |
| finished | {_text(p["finishedOn"])} |
| signing key | `{key_id}` |

{LIMITS}"""


def render_envelope(envelope: Any, trusted: Ed25519PublicKey) -> str:
    """The card for a signed attestation. Raises dsse.SignatureError unless the trusted key signed it."""
    return render(canonical.loads(dsse.verify(envelope, trusted)), keys.key_id(trusted))
