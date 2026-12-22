"""ci/find-lra.sh in a sparse checkout, which is how the monorepo's push gate checks this project."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest
from helpers import git

SCRIPT = Path(__file__).resolve().parents[1] / "ci" / "find-lra.sh"


@pytest.fixture
def mono(tmp_path, monkeypatch):
    monkeypatch.delenv("EVAL_ATTEST_LRA_DIR", raising=False)
    root = tmp_path / "mono"
    for name in ("src/x.py", "examples/a.md", "tests/t.py", ".gitignore"):
        path = root / "local-repo-assistant" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(name)
    # The monorepo's own attributes, which strip these from `git archive`.
    (root / ".gitattributes").write_text("*.md export-ignore\ntests export-ignore\nexamples export-ignore\n")
    (root / "eval-attest" / "ci").mkdir(parents=True)
    shutil.copy(SCRIPT, root / "eval-attest" / "ci")
    git(root, "init", "-q")
    git(root, "add", "-A", "-f")
    git(root, "commit", "-qm", "all")
    return root


def find(mono, out):
    script = mono / "eval-attest" / "ci" / "find-lra.sh"
    done = subprocess.run(["bash", str(script), str(out)], capture_output=True, text=True, env=dict(os.environ))
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def test_sparse_checkout_gets_a_complete_copy(mono, tmp_path):
    git(mono, "sparse-checkout", "set", "eval-attest")
    assert not (mono / "local-repo-assistant").exists()
    before = git(mono, "status", "--porcelain")
    found = Path(find(mono, tmp_path / "out"))
    assert (found / "examples" / "a.md").read_text() == "examples/a.md"
    assert git(found, "rev-parse", "HEAD:local-repo-assistant") == git(mono, "rev-parse", "HEAD:local-repo-assistant")
    assert git(mono, "status", "--porcelain") == before, "the repo's own index is untouched"


def test_sibling_folder_is_used_in_place(mono, tmp_path):
    assert Path(find(mono, tmp_path / "out")).samefile(mono / "local-repo-assistant")


def test_nothing_is_printed_without_lra(mono, tmp_path):
    git(mono, "rm", "-rqf", "local-repo-assistant")
    git(mono, "commit", "-qm", "gone")
    assert find(mono, tmp_path / "out") == ""
