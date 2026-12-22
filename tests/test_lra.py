"""The wrapper around `lra eval`, against the real local-repo-assistant when it is there."""

import json
import os
import shutil
from pathlib import Path

import pytest
from helpers import git

from eval_attest.evaluators import EvaluatorError, lra
from eval_attest.manifest import build

HERE = Path(__file__).resolve().parents[1]
LRA = Path(os.environ.get("EVAL_ATTEST_LRA_DIR") or HERE.parent / "local-repo-assistant")
needs_lra = pytest.mark.skipif(
    not (LRA / "src").is_dir() or not shutil.which("pdftotext"), reason="needs local-repo-assistant and pdftotext"
)


@pytest.fixture(scope="module")
def tool(tmp_path_factory):
    """A committed copy, so tests can dirty it and never touch the real folder."""
    repo = tmp_path_factory.mktemp("lra") / "repo"
    skip = shutil.ignore_patterns(".venv", ".data", ".lra", "__pycache__")
    shutil.copytree(LRA, repo / "lra", ignore=skip)
    git(repo, "init", "-q")
    git(repo, "add", "-A", "-f")
    git(repo, "commit", "-qm", "copy")
    return repo / "lra"


@needs_lra
def test_scores_match_what_lra_eval_prints(tool):
    run = lra.evaluate(tool)
    assert len(run.items) == run.reported["questions"] == 28
    for name in ("hit@1", "hit@3", "hit@5", "mrr"):
        scores = [i["scores"][name] for i in run.items]
        assert sum(scores) / len(scores) == pytest.approx(run.reported[name], abs=1e-12)
    assert run.kinds == {"hit@1": "proportion", "hit@3": "proportion", "hit@5": "proportion", "mrr": "mean"}


@needs_lra
def test_the_dataset_folder_is_left_untouched(tool):
    corpus = tool / "examples" / "corpus" / "greenhouse"
    before = build({"corpus": corpus})
    lra.evaluate(tool)
    assert build({"corpus": corpus}) == before
    assert not (corpus / ".lra").exists()


@needs_lra
def test_two_runs_give_the_same_items(tool):
    assert lra.evaluate(tool).items == lra.evaluate(tool).items


@needs_lra
def test_config_records_what_was_run(tool):
    config = lra.evaluate(tool, k=3).config
    assert config["k"] == 3 and config["retriever"] == "bm25"
    json.dumps(config)


def test_a_folder_that_is_not_lra_is_refused(tmp_path):
    with pytest.raises(EvaluatorError, match="local-repo-assistant"):
        lra.evaluate(tmp_path)


@needs_lra
def test_pdfs_without_pdftotext_are_refused(tool, monkeypatch):
    # lra skips PDFs quietly without it, so the score would be for a smaller dataset than the attested one.
    monkeypatch.setattr(lra.shutil, "which", lambda name: None)
    with pytest.raises(EvaluatorError, match="pdftotext"):
        lra.evaluate(tool)


def test_a_total_that_disagrees_with_the_items_is_refused():
    items = [{"id": "case-001", "scores": {"mrr": 1.0}}]
    with pytest.raises(EvaluatorError, match="mrr"):
        lra.cross_check(items, {"mrr": 0.5, "questions": 1.0})
    with pytest.raises(EvaluatorError, match="questions"):
        lra.cross_check(items, {"mrr": 1.0, "questions": 2.0})


@needs_lra
def test_no_cutoff_beyond_k_is_scored(tool):
    # `lra eval -k 1` prints hit@3 too, but only one passage was retrieved.
    assert set(lra.evaluate(tool, k=1).kinds) == {"hit@1", "mrr"}


@pytest.mark.parametrize("k", [0, -1])
def test_k_must_be_positive(k):
    with pytest.raises(EvaluatorError, match="k must"):
        lra.evaluate(LRA, k=k)
