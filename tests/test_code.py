import pytest
from helpers import git

from eval_attest.code import CodeError, describe


def test_describes_commit_and_folder_tree(ev):
    code = describe(ev.tool)
    assert code == {
        "commit": git(ev.repo, "rev-parse", "HEAD"),
        "tree": git(ev.repo, "rev-parse", "HEAD:tool"),
        "path": "tool",
        "dirty": False,
    }


def test_tree_survives_commits_elsewhere_but_commit_does_not(ev):
    before = describe(ev.tool)
    (ev.repo / "other.txt").write_text("x")
    git(ev.repo, "add", ".")
    git(ev.repo, "commit", "-qm", "two")
    after = describe(ev.tool)
    assert after["tree"] == before["tree"] and after["commit"] != before["commit"]


@pytest.mark.parametrize("name", ["eval.py", "untracked.py"])
def test_uncommitted_changes_are_dirty(ev, name):
    (ev.tool / name).write_text("changed")
    assert describe(ev.tool)["dirty"] is True


def test_repo_root_works(ev):
    assert describe(ev.repo)["path"] == ""


def test_outside_git_is_an_error(tmp_path):
    with pytest.raises(CodeError, match="git"):
        describe(tmp_path)
