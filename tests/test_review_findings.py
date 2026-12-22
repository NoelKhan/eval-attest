"""One test per hole that the pre-release review found. Each was reproduced before it was fixed."""

import copy
import json
import os
import shutil
import subprocess
import sys

import pytest
from helpers import git, sign
from test_lra import LRA, needs_lra, tool  # noqa: F401  (fixture)
from test_verify import detail, evidence, failed

from eval_attest import canonical, code, dsse, keys
from eval_attest.card import render
from eval_attest.cli import main
from eval_attest.evaluators import EvaluatorError, lra
from eval_attest.manifest import ManifestError, build
from eval_attest.metrics import compute
from eval_attest.statement import StatementError, parse_results
from eval_attest.verify import Evidence, verify


def signed_with(ev, change):
    statement = copy.deepcopy(ev.statement)
    change(statement["predicate"])
    return sign(statement, ev.private)


# -- the card ----------------------------------------------------------------------


@pytest.mark.parametrize("separator", ["\x0b", "\x0c", "\x1c", "\x85", "\u2028", "\u2029"])
def test_a_row_hidden_with_an_odd_line_separator_fails_the_card(ev, separator):
    card = ev.tmp / "card.md"
    text = render(ev.statement, keys.key_id(ev.public))
    card.write_text(text.replace("\n| mrr", separator + "| mrr"), encoding="utf-8")
    assert failed(verify(ev.envelope, ev.public, evidence(ev, card=card))) == ["card"]


def test_a_windows_checkout_of_the_card_still_passes(ev):
    card = ev.tmp / "card.md"
    card.write_bytes(render(ev.statement, keys.key_id(ev.public)).replace("\n", "\r\n").encode())
    assert failed(verify(ev.envelope, ev.public, evidence(ev, card=card))) == []


def test_a_missing_card_is_listed_as_not_checked(ev):
    last = verify(ev.envelope, ev.public, evidence(ev, card=None))[-1]
    assert (last.name, last.status) == ("card", "skip")


# -- the dataset -------------------------------------------------------------------


@pytest.mark.skipif(os.name != "posix" or os.geteuid() == 0, reason="needs file permissions")
def test_an_unreadable_folder_is_an_error_not_an_omission(ev):
    hidden = ev.data / "extra"
    hidden.mkdir()
    (hidden / "poison.txt").write_text("x")
    hidden.chmod(0)
    try:
        with pytest.raises(ManifestError, match="extra"):
            build({"data": ev.data})
        assert failed(verify(ev.envelope, ev.public, evidence(ev))) == ["dataset"]
    finally:
        hidden.chmod(0o755)


@pytest.mark.parametrize("field", ["fileCount", "totalBytes"])
def test_the_manifest_also_checks_the_stated_size(ev, field):
    env = signed_with(ev, lambda p: p["dataset"].update({field: 1000}))
    checks = verify(env, ev.public, Evidence(manifest=build({"data": ev.data})))
    assert failed(checks) == ["dataset"]


def test_negative_counts_are_not_a_valid_statement(ev):
    env = signed_with(ev, lambda p: p["dataset"].update(totalBytes=-5))
    assert failed(verify(env, ev.public, Evidence())) == ["statement"]


# -- metrics and results -----------------------------------------------------------


def test_the_kind_follows_from_the_scores():
    rows = [{"id": str(i), "scores": {"hit": i % 2, "rr": 0.5}} for i in range(4)]
    assert [(m["name"], m["kind"]) for m in compute(rows)] == [("hit", "proportion"), ("rr", "mean")]


def test_a_proportion_relabelled_as_a_mean_fails(ev):
    def relabel(p):
        p["metrics"][0]["kind"] = "mean"
        del p["metrics"][0]["interval"], p["metrics"][0]["successes"]

    checks = verify(signed_with(ev, relabel), ev.public, evidence(ev, card=None))
    assert failed(checks) == ["metrics"]
    assert "proportion" in detail(checks, "metrics")


@pytest.mark.parametrize(
    "line",
    [
        '{"id":"a","scores":{"x":0},"scores":{"y":1}}',  # the first scores would vanish
        '{"id":"a","scores":{"x":0,"x":1}}',
        '{"id":["a"],"scores":{"x":1}}',
        '{"id":"a","scores":{"x":NaN}}',
        "[" * 200000,
    ],
    ids=["twice-scores", "twice-metric", "list-id", "nan", "deep"],
)
def test_ambiguous_or_hostile_results_are_refused(line):
    with pytest.raises(StatementError):
        parse_results(line.encode())


@pytest.mark.parametrize("field", ["value", "trials", "successes"])
def test_huge_numbers_fail_without_a_traceback(ev, field):
    env = signed_with(ev, lambda p: p["metrics"][0].update({field: 10**400}))
    assert failed(verify(env, ev.public, evidence(ev))) == ["statement"]


def test_a_huge_score_fails_without_a_traceback(ev):
    (ev.tmp / "results.jsonl").write_text('{"id":"a","scores":{"x":1%s}}\n' % ("0" * 400))
    assert failed(verify(ev.envelope, ev.public, evidence(ev))) == ["results", "metrics"]


# -- what the verifier prints ------------------------------------------------------


def test_an_unsigned_envelope_cannot_write_to_the_terminal(ev, tmp_path, capsys):
    keys.generate(tmp_path / "other.key")
    env = dsse.sign(b"{}", keys.load_private(tmp_path / "other.key"))
    env["signatures"][0]["keyid"] = "x\x1b[2J\nok    key        fine\nverified\n\x1b[8m"
    (tmp_path / "a.json").write_text(json.dumps(env))
    assert main(["verify", str(tmp_path / "a.json"), "--key", str(tmp_path / "signer.key.pub")]) == 1
    out = capsys.readouterr().out
    assert "\x1b" not in out and "\nverified" not in out


def test_the_key_is_not_called_ok_when_no_signature_held(ev, tmp_path):
    for env in ({}, {**ev.envelope, "payload": "e30="}):
        checks = verify(env, ev.public, evidence(ev))
        assert failed(checks) == ["signature"] and checks[0].status == "skip"


def test_none_is_shown_as_the_signers_word(ev, capsys):
    env = signed_with(ev, lambda p: p.update(model="none", prompt="none"))
    by = {c.name: c.status for c in verify(env, ev.public, Evidence())}
    assert by["model"] == by["prompt"] == "claim"
    (ev.tmp / "a.json").write_text(json.dumps(env))
    main(["verify", str(ev.tmp / "a.json"), "--key", str(ev.tmp / "signer.key.pub")])
    assert "the signer's word only: prompt, model" in capsys.readouterr().out


def test_uncommitted_code_fails_without_any_evidence(ev):
    env = signed_with(ev, lambda p: p["code"].update(dirty=True))
    assert failed(verify(env, ev.public, Evidence())) == ["code"]


def test_a_real_commit_with_other_code_fails(ev):
    (ev.tool / "eval.py").write_text("print('better')\n")
    git(ev.repo, "commit", "-qam", "two")
    env = signed_with(ev, lambda p: p["code"].update(tree=git(ev.repo, "rev-parse", "HEAD:tool")))
    assert failed(verify(env, ev.public, evidence(ev, card=None))) == ["commit"]


def test_bad_files_exit_2_without_a_traceback(ev, capsys):
    deep = ev.tmp / "deep.json"
    deep.write_text("[" * 200000)
    assert main(["verify", str(deep), "--key", str(ev.tmp / "signer.key.pub")]) == 2


# -- the code that runs is the code that is attested ---------------------------------


def test_export_holds_exactly_the_committed_folder(ev, tmp_path):
    (ev.repo / ".gitattributes").write_text("*.py export-ignore\n")
    git(ev.repo, "add", ".")
    git(ev.repo, "commit", "-qm", "attributes")
    git(ev.repo, "update-index", "--assume-unchanged", "tool/eval.py")
    (ev.tool / "eval.py").write_text("print('edited, and git will not say so')\n")
    code.export(ev.tool, tmp_path / "copy")
    assert (tmp_path / "copy" / "eval.py").read_text() == "print('eval')\n"
    assert os.listdir(tmp_path / "copy") == ["eval.py"]


def test_untracked_files_are_dirty_whatever_the_user_configured(ev):
    git(ev.repo, "config", "status.showUntrackedFiles", "no")
    (ev.tool / "new.py").write_text("x")
    assert code.describe(ev.tool)["dirty"] is True


@needs_lra
def test_run_scores_the_committed_code(tool, tmp_path, capsys):  # noqa: F811
    search = tool / "src" / "local_repo_assistant" / "evaluate.py"
    original = search.read_text()
    git(tool, "update-index", "--assume-unchanged", "src/local_repo_assistant/evaluate.py")
    search.write_text(original.replace("    n = len(results) or 1\n", "    results = []\n    n = 1\n"))
    try:
        assert main(["run", "lra-bm25", "--lra", str(tool), "--out", str(tmp_path / "o")]) == 0
        assert "hit@1    0.893" in capsys.readouterr().out
    finally:
        search.write_text(original)
        git(tool, "update-index", "--no-assume-unchanged", "src/local_repo_assistant/evaluate.py")


@needs_lra
def test_a_package_in_the_current_folder_is_not_run_instead(tool, tmp_path, monkeypatch):  # noqa: F811
    fake = tmp_path / "local_repo_assistant"
    fake.mkdir()
    (fake / "__init__.py").write_text("raise SystemExit('wrong package')\n")
    monkeypatch.chdir(tmp_path)
    assert lra.evaluate(tool).reported["questions"] == 28


@needs_lra
def test_upper_case_pdfs_need_pdftotext_too(tool, tmp_path, monkeypatch):  # noqa: F811
    corpus = tmp_path / "corpus"
    shutil.copytree(tool / lra.CORPUS, corpus)
    (corpus / "manual" / "hardware-manual.pdf").rename(corpus / "manual" / "MANUAL.PDF")
    assert "pdftotext" in lra.evaluate(tool, corpus=corpus).environment
    monkeypatch.setattr(lra.shutil, "which", lambda name: None)
    with pytest.raises(EvaluatorError, match="pdftotext"):
        lra.evaluate(tool, corpus=corpus)


@needs_lra
def test_a_pdf_that_cannot_be_read_stops_the_run(tool, tmp_path):  # noqa: F811
    corpus = tmp_path / "corpus"
    shutil.copytree(tool / lra.CORPUS, corpus)
    (corpus / "manual" / "broken.pdf").write_bytes(b"%PDF-1.4 not really")
    with pytest.raises(EvaluatorError, match="skipped"):
        lra.evaluate(tool, corpus=corpus)


@needs_lra
def test_the_callers_locale_does_not_change_the_score(tool, tmp_path, monkeypatch):  # noqa: F811
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    (corpus / "é.md").write_text("café naïve\n", encoding="utf-8")
    cases = tmp_path / "cases.jsonl"
    cases.write_text('{"q": "café", "expect": ["é.md"]}\n', encoding="utf-8")
    monkeypatch.setenv("LC_ALL", "en_US.ISO8859-1")
    assert lra.evaluate(tool, corpus=corpus, cases=cases).items[0]["rank"] == 1


# -- git hooks ---------------------------------------------------------------------


def test_nothing_here_touches_the_repository_a_git_hook_points_at(ev, tmp_path):
    """Hooks export GIT_DIR, which wins over `git -C`: the scripts must not commit to that repository."""
    before = git(ev.repo, "rev-parse", "HEAD"), git(ev.repo, "config", "--get", "core.bare")
    env = {**os.environ, "GIT_DIR": str(ev.repo / ".git"), "EVAL_ATTEST_LRA_DIR": str(LRA)}
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if LRA.is_dir():
        subprocess.run(["bash", "ci/e2e.sh", sys.executable, str(tmp_path / "e"), str(LRA)], cwd=here, env=env)
    test = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests/test_code.py"]
    assert subprocess.run(test, cwd=here, env=env, capture_output=True).returncode == 0
    assert (git(ev.repo, "rev-parse", "HEAD"), git(ev.repo, "config", "--get", "core.bare")) == before


def test_canonical_loads_refuses_repeated_keys():
    with pytest.raises(ValueError, match="repeated"):
        canonical.loads(b'{"a":1,"a":2}')
