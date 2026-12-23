"""One test per hole that the second review found, after v1 was published. Each was seen to fail first."""

import copy
import json
import os
from pathlib import Path

import pytest
from helpers import sign
from test_verify import detail, evidence, failed

from eval_attest import bundle, keys
from eval_attest.card import render
from eval_attest.cli import main
from eval_attest.manifest import build, root_of
from eval_attest.verify import Evidence, verify


def signed_with(ev, change):
    statement = copy.deepcopy(ev.statement)
    change(statement["predicate"])
    return statement, sign(statement, ev.private)


def command(ev, *extra, envelope=None):
    """The `verify` command line with full evidence, less what `extra` replaces."""
    (ev.tmp / "a.json").write_text(json.dumps(envelope or ev.envelope))
    given = {
        "--dataset": f"data={ev.data}",
        "--results": ev.tmp / "results.jsonl",
        "--config": ev.tmp / "config.json",
        "--prompt": ev.tmp / "prompt.txt",
        "--model-sha256": "ab" * 32,
        "--code": ev.tool,
    }
    rest = [str(a) for name, value in given.items() if name not in extra for a in (name, value)]
    return ["verify", str(ev.tmp / "a.json"), "--key", str(ev.tmp / "signer.key.pub"), *rest, *map(str, extra)]


# -- the statement -----------------------------------------------------------------


@pytest.mark.parametrize(
    "extra",
    [
        {"successes": 4},
        {"interval": {"method": "wilson", "confidence": 0.95, "low": 0.99, "high": 1.0}},
        {"interval": None},
    ],
    ids=["successes", "interval", "null-interval"],
)
def test_a_mean_cannot_carry_the_fields_of_a_proportion(ev, extra):
    st, env = signed_with(ev, lambda p: p["metrics"][1].update(extra))
    assert st["predicate"]["metrics"][1]["kind"] == "mean"
    checks = verify(env, ev.public, evidence(ev))
    assert failed(checks) == ["statement"]
    assert next(iter(extra)) in detail(checks, "statement")


LABELS = {
    "metric": lambda p, v: p["metrics"][0].update(name=v),
    "dataset": lambda p, v: p["dataset"].update(name=v),
    "model": lambda p, v: p["model"].update(name=v),
    "evaluator": lambda p, v: p["evaluator"].update(name=v),
    "evaluator-version": lambda p, v: p["evaluator"].update(version=v),
    "finished": lambda p, v: p.update(finishedOn=v),
}


@pytest.mark.parametrize("where", LABELS)
def test_no_label_on_the_card_can_hold_terminal_codes(ev, where):
    _, env = signed_with(ev, lambda p: LABELS[where](p, "toy\x1bc"))
    assert failed(verify(env, ev.public, Evidence())) == ["statement"]


@pytest.mark.parametrize(
    "label",
    [
        "a\x9b2J",
        "a\x08",
        "a\u202eb",
        "a\u200b",
        "a ",
        " a",
        "a  b",
        "a\tb",
        "a\u00a0b",
        "a\ufe0f",
        "a\u3164",
        "a\u2800",
    ],
    ids=ascii,
)
def test_a_label_that_displays_as_something_else_is_refused(ev, label):
    _, env = signed_with(ev, lambda p: p["metrics"][0].update(name=label))
    assert failed(verify(env, ev.public, Evidence())) == ["statement"]


@pytest.mark.parametrize("label", ["hit@1", "greenhouse (local-repo-assistant)", "Überprüfung 漢字 🌱"])
def test_ordinary_labels_are_fine(ev, label):
    _, env = signed_with(ev, lambda p: p["dataset"].update(name=label))
    assert failed(verify(env, ev.public, Evidence())) == []


def test_the_card_itself_escapes_terminal_codes(ev):
    st, _ = signed_with(ev, lambda p: p["dataset"].update(name="toy\x1bc\x9b2J\x08"))
    assert all(c.isprintable() for c in render(st, keys.key_id(ev.public)).replace("\n", ""))


# -- the card ----------------------------------------------------------------------


@pytest.mark.parametrize("ending", [b"\r", b"\r\r\n"], ids=ascii)
def test_a_row_hidden_with_a_bare_carriage_return_fails_the_card(ev, ending):
    card = ev.tmp / "card.md"
    card.write_bytes(render(ev.statement, keys.key_id(ev.public)).encode().replace(b"\n| mrr", ending + b"| mrr"))
    assert failed(verify(ev.envelope, ev.public, evidence(ev, card=card))) == ["card"]


# -- results -----------------------------------------------------------------------


def test_scores_that_overflow_when_summed_fail_without_a_traceback(ev):
    big = ev.tmp / "big.jsonl"
    big.write_text('{"id":"a","scores":{"x":1e308}}\n{"id":"b","scores":{"x":1e308}}\n')
    checks = verify(ev.envelope, ev.public, evidence(ev, results=big))
    assert failed(checks) == ["results", "metrics"]
    assert "x" in detail(checks, "metrics")


@pytest.mark.skipif(not os.path.isdir("/dev/fd"), reason="needs /dev/fd")
def test_results_can_come_through_a_pipe(ev):
    """As with --results <(zcat results.jsonl.gz): a second read of the same path finds nothing."""
    reader, writer = os.pipe()
    os.write(writer, (ev.tmp / "results.jsonl").read_bytes())
    os.close(writer)
    try:
        assert failed(verify(ev.envelope, ev.public, evidence(ev, results=Path(f"/dev/fd/{reader}")))) == []
    finally:
        os.close(reader)


# -- the manifest and the command line -----------------------------------------------


@pytest.mark.parametrize(
    "false",
    [{"root": "0" * 64}, {"fileCount": 9999}, {"totalBytes": 10**12}, {"algorithm": "md5"}],
    ids=lambda f: next(iter(f)),
)
def test_a_manifest_that_misdescribes_itself_fails(ev, false):
    checks = verify(ev.envelope, ev.public, evidence(ev, manifest={**build({"data": ev.data}), **false}))
    assert failed(checks) == ["dataset"]
    assert "manifest" in detail(checks, "dataset")


@pytest.mark.parametrize("content", ["null", "[]", "0"])
def test_a_manifest_that_is_not_an_object_is_refused(ev, content, capsys):
    (ev.tmp / "m.json").write_text(content)
    assert main(command(ev, "--manifest", ev.tmp / "m.json")) == 2
    assert "m.json" in capsys.readouterr().err


ENTRY = {"path": "z", "sha256": "0" * 64, "size": 1}


@pytest.mark.parametrize(
    "files",
    [
        [{**ENTRY, "path": 1}, ENTRY],
        [{**ENTRY, "sha256": "x"}],
        [{**ENTRY, "size": -1}],
        [{**ENTRY, "size": True}],
        [ENTRY, {**ENTRY, "size": 2}],
        [{"path": "z", "sha256": "0" * 64}],
        ["z"],
        {"z": 1},
    ],
    ids=["path", "sha256", "negative", "bool", "twice", "no-size", "text", "object"],
)
def test_a_signed_manifest_with_odd_entries_fails_without_a_traceback(ev, files):
    try:
        root, size = root_of(files), sum(f["size"] for f in files)
    except (KeyError, TypeError, ValueError):
        root, size = "0" * 64, 1
    listing = {"algorithm": "rfc6962-sha256", "root": root, "fileCount": len(files), "totalBytes": size, "files": files}
    named = {"merkleRoot": root, "fileCount": len(files), "totalBytes": max(size, 0)}
    _, env = signed_with(ev, lambda p: p["dataset"].update(named))
    checks = verify(env, ev.public, evidence(ev, manifest=listing, card=None))
    assert failed(checks) == ["dataset"]
    assert "not readable" in detail(checks, "dataset")


def test_a_dataset_part_given_twice_is_refused(ev, capsys):
    good = f"data={ev.data}"
    assert main(command(ev, "--dataset", "data=/nonexistent", "--dataset", good)) == 2
    assert "data" in capsys.readouterr().err


def test_sign_refuses_a_bundle_whose_manifest_is_null(ev):
    """null would otherwise count as "no manifest", and go unchecked."""
    (ev.tmp / "statement.json").write_text(json.dumps(ev.statement))
    (ev.tmp / "manifest.json").write_text("null")
    with pytest.raises(bundle.BundleError, match="manifest"):
        bundle.sign(ev.tmp, ev.private)
