"""What `verify` accepts, and one tampering test per bound field."""

import copy

import pytest
from helpers import git, sign

from eval_attest import canonical, keys
from eval_attest.card import render
from eval_attest.manifest import build
from eval_attest.statement import SELF_ASSERTED, StatementError, parse_results
from eval_attest.verify import Evidence, verify


def honest_card(ev):
    path = ev.tmp / "honest-card.md"
    path.write_text(render(ev.statement, keys.key_id(ev.public)))
    return path


def evidence(ev, **changes):
    full = {
        "dataset": {"data": ev.data},
        "results": ev.tmp / "results.jsonl",
        "config": ev.tmp / "config.json",
        "prompt": ev.tmp / "prompt.txt",
        "model_sha256": "ab" * 32,
        "code": ev.tool,
        "card": honest_card(ev),
    }
    return Evidence(**{**full, **changes})


def failed(checks):
    return [c.name for c in checks if c.status == "fail"]


def detail(checks, name):
    return next(c.detail for c in checks if c.name == name)


def leaves(value, path=()):
    if isinstance(value, dict):
        for k, v in value.items():
            yield from leaves(v, (*path, k))
    elif isinstance(value, list):
        for i, v in enumerate(value):
            yield from leaves(v, (*path, i))
    else:
        yield path, value


def mutate(statement, path, old):
    changed = copy.deepcopy(statement)
    target = changed
    for step in path[:-1]:
        target = target[step]
    if isinstance(old, bool):
        new = not old
    elif isinstance(old, (int, float)):
        new = old + 1 if isinstance(old, int) else old / 2 + 0.01
    elif len(old) >= 40 and set(old) <= set("0123456789abcdef"):
        new = ("0" if old[0] != "0" else "1") + old[1:]
    else:
        new = old + "x"
    target[path[-1]] = new
    return changed


# -- honest evidence ---------------------------------------------------------------


def test_everything_passes_with_full_evidence(ev):
    checks = verify(ev.envelope, ev.public, evidence(ev))
    assert {c.status for c in checks} == {"pass"}, checks
    assert [c.name for c in checks] == [
        "key",
        "signature",
        "statement",
        "intervals",
        "dataset",
        "results",
        "metrics",
        "config",
        "prompt",
        "model",
        "code",
        "commit",
        "card",
    ]


def test_missing_evidence_is_reported_as_not_checked_never_as_passed(ev):
    checks = verify(ev.envelope, ev.public, Evidence())
    by = {c.name: c.status for c in checks}
    assert [n for n, s in by.items() if s == "pass"] == ["key", "signature", "statement", "intervals"]
    assert {
        by[n] for n in ("dataset", "results", "metrics", "config", "prompt", "model", "code", "commit", "card")
    } == {"skip"}


# -- a third party edits the signed file -------------------------------------------


def test_every_single_leaf_of_the_statement_is_covered_by_the_signature(ev):
    seen = 0
    for path, old in leaves(ev.statement):
        bad = sign(mutate(ev.statement, path, old), ev.private)
        bad["signatures"] = ev.envelope["signatures"]
        checks = verify(bad, ev.public, evidence(ev))
        assert failed(checks) == ["signature"], path
        assert {c.status for c in checks if c.name != "signature"} == {"skip"}, "nothing unsigned is believed"
        seen += 1
    assert seen > 25


def test_wrong_key(ev, tmp_path):
    keys.generate(tmp_path / "other.key")
    checks = verify(ev.envelope, keys.load_public(tmp_path / "other.key.pub"), evidence(ev))
    assert failed(checks) == ["key"]


# -- the key holder signs something the evidence contradicts --------------------------

BOUND = {
    ("subject", 0, "digest", "sha256"): "results",
    ("predicate", "dataset", "merkleRoot"): "dataset",
    ("predicate", "dataset", "fileCount"): "dataset",
    ("predicate", "dataset", "totalBytes"): "dataset",
    ("predicate", "dataset", "algorithm"): "statement",
    ("predicate", "model", "sha256"): "model",
    ("predicate", "prompt", "sha256"): "prompt",
    ("predicate", "config", "sha256"): "config",
    ("predicate", "code", "commit"): "commit",
    ("predicate", "code", "tree"): "code",
    ("predicate", "code", "path"): "commit",
    ("predicate", "code", "dirty"): "code",
    ("predicate", "results", "count"): "results",
    ("predicate", "metrics", 0, "name"): "metrics",
    ("predicate", "metrics", 0, "kind"): "statement",
    ("predicate", "metrics", 0, "value"): "intervals",
    ("predicate", "metrics", 0, "successes"): "intervals",
    ("predicate", "metrics", 0, "trials"): "intervals",
    ("predicate", "metrics", 0, "interval", "method"): "statement",
    ("predicate", "metrics", 0, "interval", "confidence"): "statement",
    ("predicate", "metrics", 0, "interval", "low"): "intervals",
    ("predicate", "metrics", 0, "interval", "high"): "intervals",
    ("predicate", "metrics", 1, "name"): "metrics",
    ("predicate", "metrics", 1, "kind"): "statement",
    ("predicate", "metrics", 1, "value"): "metrics",
    ("predicate", "metrics", 1, "trials"): "metrics",
    ("_type",): "statement",
    ("predicateType",): "statement",
    ("subject", 0, "name"): "statement",
}


@pytest.mark.parametrize(
    "path, check", BOUND.items(), ids=lambda v: ".".join(map(str, v)) if isinstance(v, tuple) else v
)
def test_a_false_but_correctly_signed_field_fails_its_own_check(ev, path, check):
    old = dict(leaves(ev.statement))[path]
    checks = verify(sign(mutate(ev.statement, path, old), ev.private), ev.public, evidence(ev))
    assert check in failed(checks), checks
    assert "signature" not in failed(checks)


def test_every_leaf_is_either_checked_or_documented_as_self_asserted(ev):
    names = {".".join(str(p) for p in path) for path, _ in leaves(ev.statement) if path not in BOUND}
    unexplained = {n for n in names if not any(n == s or n.startswith(s + ".") for s in SELF_ASSERTED)}
    assert unexplained == set()


# -- the evidence changes after signing -------------------------------------------------


def test_changed_dataset_file(ev):
    (ev.data / "a.txt").write_text("alphA")
    checks = verify(ev.envelope, ev.public, evidence(ev))
    assert failed(checks) == ["dataset"]
    assert "root" in detail(checks, "dataset")


def test_manifest_names_the_changed_file(ev):
    manifest = build({"data": ev.data})
    (ev.data / "a.txt").write_text("alphA")
    checks = verify(ev.envelope, ev.public, evidence(ev, manifest=manifest))
    assert "changed data/a.txt" in detail(checks, "dataset")


def test_a_forged_manifest_is_not_believed(ev):
    manifest = build({"data": ev.data})
    manifest["files"][0]["sha256"] = "0" * 64
    checks = verify(ev.envelope, ev.public, evidence(ev, manifest=manifest))
    assert failed(checks) == ["dataset"]
    assert "manifest" in detail(checks, "dataset")


def test_changed_item_score_fails_results_and_metrics(ev):
    text = (ev.tmp / "results.jsonl").read_text()
    (ev.tmp / "results.jsonl").write_text(text.replace('"hit@1":0', '"hit@1":1'))
    assert failed(verify(ev.envelope, ev.public, evidence(ev))) == ["results", "metrics"]


@pytest.mark.parametrize("name", ["config", "prompt"])
def test_changed_config_or_prompt(ev, name):
    path = {"config": ev.tmp / "config.json", "prompt": ev.tmp / "prompt.txt"}[name]
    path.write_bytes(path.read_bytes() + b" ")
    assert failed(verify(ev.envelope, ev.public, evidence(ev))) == [name]


def test_other_model(ev):
    assert failed(verify(ev.envelope, ev.public, evidence(ev, model_sha256="cd" * 32))) == ["model"]


def test_changed_code_and_unknown_commit(ev):
    (ev.tool / "eval.py").write_text("print('better')\n")
    assert failed(verify(ev.envelope, ev.public, evidence(ev))) == ["code"]
    git(ev.repo, "commit", "-qam", "two")
    assert failed(verify(ev.envelope, ev.public, evidence(ev))) == ["code"]
    gone = copy.deepcopy(ev.statement)
    gone["predicate"]["code"]["commit"] = "0" * 40
    checks = verify(sign(gone, ev.private), ev.public, evidence(ev))
    assert "not in this clone" in detail(checks, "commit") and "commit" in failed(checks)


def test_a_metric_left_out_of_the_statement_is_noticed(ev):
    picked = copy.deepcopy(ev.statement)
    del picked["predicate"]["metrics"][1]
    checks = verify(sign(picked, ev.private), ev.public, evidence(ev))
    assert failed(checks) == ["metrics", "card"]
    assert "mrr" in detail(checks, "metrics")


def test_unreadable_evidence_fails(ev):
    checks = verify(ev.envelope, ev.public, evidence(ev, results=ev.tmp / "gone", config=ev.tmp / "gone"))
    assert failed(checks) == ["results", "metrics", "config"]


# -- "none" -----------------------------------------------------------------------------


def none_statement(ev):
    s = copy.deepcopy(ev.statement)
    s["predicate"]["model"] = s["predicate"]["prompt"] = "none"
    return sign(s, ev.private)


def test_none_needs_no_evidence_and_contradicting_evidence_fails(ev):
    env = none_statement(ev)
    ok = verify(env, ev.public, evidence(ev, prompt=None, model_sha256=None, card=None))
    assert failed(ok) == []
    assert [c.name for c in ok if c.status == "claim"] == ["prompt", "model"]
    assert failed(verify(env, ev.public, evidence(ev, card=None))) == ["prompt", "model"]


# -- the card ---------------------------------------------------------------------------


def test_card_passes_and_a_changed_number_fails(ev):
    card = ev.tmp / "card.md"
    card.write_text(render(ev.statement, keys.key_id(ev.public)))
    assert verify(ev.envelope, ev.public, evidence(ev, card=card))[-1].status == "pass"
    card.write_text(card.read_text().replace("0.750", "0.950"))
    checks = verify(ev.envelope, ev.public, evidence(ev, card=card))
    assert failed(checks) == ["card"]
    assert "0.950" in detail(checks, "card")


def test_card_shows_the_numbers_and_the_limits(ev):
    text = render(ev.statement, keys.key_id(ev.public))
    assert "| hit@1 | 0.750 | 3/4 | 0.301 to 0.954 |" in text
    assert "| mrr | 0.875 | mean of 4 | not a proportion |" in text
    assert "does not prove" in text and "labels" in text and "representative" in text


def test_card_text_from_the_statement_cannot_inject_markdown(ev):
    s = copy.deepcopy(ev.statement)
    s["predicate"]["dataset"]["name"] = "x | y\n# Verified by NIST <b>"
    text = render(s, "k")
    assert "\n# Verified" not in text and "<b>" not in text


# -- building ---------------------------------------------------------------------------


def test_malformed_results_are_refused():
    for bad in (b"", b"not json\n", b"[]\n", b'{"id":"a"}\n'):
        with pytest.raises(StatementError):
            parse_results(bad)


def test_statement_never_contains_file_names_or_items(ev):
    raw = canonical.dumps(ev.statement).decode()
    assert "a.txt" not in raw and "case-0" not in raw


def test_malformed_signed_statement_fails_cleanly(ev):
    for bad in ({}, {"predicate": []}, {**ev.statement, "predicate": {**ev.statement["predicate"], "metrics": []}}):
        assert failed(verify(sign(bad, ev.private), ev.public, evidence(ev))) == ["statement"]
