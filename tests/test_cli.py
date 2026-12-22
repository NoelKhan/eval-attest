import json
import os

import pytest
from helpers import git
from test_lra import needs_lra, tool  # noqa: F401  (fixture)
from test_verify import honest_card

from eval_attest import canonical, keys
from eval_attest.cli import main


@pytest.fixture
def signed(ev, capsys):
    out = ev.tmp / "attestation.json"
    out.write_text(json.dumps(ev.envelope))
    return ev, [str(out), "--key", str(ev.tmp / "signer.key.pub")]


def full(ev):
    return [
        *("--dataset", f"data={ev.data}", "--results", str(ev.tmp / "results.jsonl")),
        *("--config", str(ev.tmp / "config.json"), "--prompt", str(ev.tmp / "prompt.txt")),
        *("--model-sha256", "ab" * 32, "--code", str(ev.tool), "--card", str(honest_card(ev))),
    ]


def test_verify_exit_codes(signed, capsys):
    ev, args = signed
    assert main(["verify", *args, *full(ev), "--strict"]) == 0
    assert "verified" in capsys.readouterr().out
    (ev.data / "a.txt").write_text("changed")
    assert main(["verify", *args, *full(ev)]) == 1
    out = capsys.readouterr().out
    assert "FAIL" in out and "dataset" in out and "NOT VERIFIED" in out


def test_verify_says_what_it_did_not_check_and_strict_fails_on_it(signed, capsys):
    _, args = signed
    assert main(["verify", *args]) == 0
    out = capsys.readouterr().out
    assert "not checked: dataset, results, metrics, config, prompt, model, code, commit, card" in out
    assert main(["verify", *args, "--strict"]) == 1


def test_verify_json(signed, capsys):
    ev, args = signed
    main(["verify", *args, *full(ev), "--json"])
    report = json.loads(capsys.readouterr().out)
    assert report["verified"] is True and report["notChecked"] == []
    assert {c["status"] for c in report["checks"]} == {"pass"}


def test_usage_errors_exit_2(signed, capsys):
    ev, args = signed
    assert main(["verify", str(ev.tmp / "gone.json"), "--key", args[2]]) == 2
    assert main(["verify", args[0], "--key", str(ev.tmp / "signer.key")]) == 2
    assert main(["verify", *args, "--dataset", "nopath"]) == 2
    assert "PRIVATE KEY" not in capsys.readouterr().err


def test_card_needs_a_good_signature(signed, capsys):
    ev, args = signed
    card = ev.tmp / "card.md"
    assert main(["card", *args, "--out", str(card)]) == 0
    assert main(["verify", *args, "--card", str(card)]) == 0
    keys.generate(ev.tmp / "other.key")
    assert main(["card", args[0], "--key", str(ev.tmp / "other.key.pub"), "--out", str(ev.tmp / "x.md")]) == 1
    assert not (ev.tmp / "x.md").exists()


def bundle(ev):
    (ev.tmp / "statement.json").write_bytes(canonical.dumps(ev.statement))
    return ["sign", str(ev.tmp), "--key", str(ev.tmp / "signer.key")]


def test_sign_writes_a_verifiable_attestation(ev, capsys):
    assert main(bundle(ev)) == 0
    key = str(ev.tmp / "signer.key.pub")
    assert main(["verify", str(ev.tmp / "attestation.json"), "--key", key, *full(ev), "--strict"]) == 0


def test_sign_refuses_a_bundle_that_contradicts_itself(ev, capsys):
    args = bundle(ev)
    text = (ev.tmp / "results.jsonl").read_text()
    (ev.tmp / "results.jsonl").write_text(text.replace('"hit@1":0', '"hit@1":1'))
    assert main(args) == 1
    assert not (ev.tmp / "attestation.json").exists()


def test_no_command_prints_the_private_key(ev, capfd):
    main(["keygen", str(ev.tmp / "new.key")])
    main(bundle(ev))
    main(["sign", str(ev.tmp), "--key", str(ev.tmp / "missing.key")])
    os.chmod(ev.tmp / "signer.key", 0o644)
    main(["sign", str(ev.tmp), "--key", str(ev.tmp / "signer.key")])
    captured = capfd.readouterr()
    for name in ("new.key", "signer.key"):
        for line in (ev.tmp / name).read_text().splitlines()[1:-1]:
            assert line not in captured.out + captured.err
            for f in ("statement.json", "attestation.json"):
                assert line not in (ev.tmp / f).read_text()


@needs_lra
def test_run_sign_card_verify_end_to_end(tool, tmp_path, capsys):  # noqa: F811
    out = tmp_path / "out"
    key = tmp_path / "k.key"
    examples = tool / "examples"
    cases = examples / "eval" / "greenhouse.jsonl"
    assert main(["run", "lra-bm25", "--lra", str(tool), "--out", str(out)]) == 0
    assert main(["keygen", str(key)]) == 0
    assert main(["sign", str(out), "--key", str(key)]) == 0
    base = [str(out / "attestation.json"), "--key", f"{key}.pub"]
    assert main(["card", *base, "--out", str(out / "card.md")]) == 0
    evidence = [
        *("--dataset", f"corpus={examples / 'corpus' / 'greenhouse'}", "--dataset", f"cases={cases}"),
        *("--manifest", str(out / "manifest.json"), "--results", str(out / "results.jsonl")),
        *("--config", str(out / "config.json"), "--code", str(tool), "--card", str(out / "card.md"), "--strict"),
    ]
    assert main(["verify", *base, *evidence]) == 0
    assert main(["run", "lra-bm25", "--lra", str(tool), "--out", str(out)]) == 2, "an existing bundle is kept"


@needs_lra
def test_run_refuses_uncommitted_code_unless_told(tool, tmp_path, capsys):  # noqa: F811
    extra = tool / "notes.txt"
    extra.write_text("x")
    try:
        assert main(["run", "lra-bm25", "--lra", str(tool), "--out", str(tmp_path / "a")]) == 2
        assert "uncommitted" in capsys.readouterr().err
        assert main(["run", "lra-bm25", "--lra", str(tool), "--out", str(tmp_path / "b"), "--allow-dirty"]) == 0
        assert json.loads((tmp_path / "b" / "statement.json").read_text())["predicate"]["code"]["dirty"] is True
    finally:
        extra.unlink()
    assert git(tool, "status", "--porcelain") == ""


@needs_lra
def test_the_published_dataset_name_can_be_chosen(tool, tmp_path, capsys):  # noqa: F811
    assert main(["run", "lra-bm25", "--lra", str(tool), "--out", str(tmp_path / "o"), "--name", "set A"]) == 0
    raw = (tmp_path / "o" / "statement.json").read_text()
    assert json.loads(raw)["predicate"]["dataset"]["name"] == "set A" and "greenhouse" not in raw
