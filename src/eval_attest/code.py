"""Which code ran: the git commit, and the git tree of the evaluated folder.

The commit names a point in one repository's history. The tree hash depends only
on the folder's contents, so it also matches in a fork or an exported copy.
"""

from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path
from typing import Any


class CodeError(ValueError):
    pass


def git(folder: Path, *args: str, index: Path | None = None) -> str:
    # Inside a git hook GIT_DIR and friends point at another repository.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    if index:
        env["GIT_INDEX_FILE"] = str(index)
    try:
        out = subprocess.run(["git", "-C", str(folder), *args], capture_output=True, text=True, env=env)
    except FileNotFoundError:
        raise CodeError("git is not installed") from None
    if out.returncode:
        raise CodeError(f"git {' '.join(args)[:60]} failed in {folder}: {out.stderr.strip()[:200]}")
    return out.stdout.strip()


def describe(folder: Path) -> dict[str, Any]:
    path = git(folder, "rev-parse", "--show-prefix").rstrip("/")
    return {
        "commit": git(folder, "rev-parse", "HEAD"),
        "tree": git(folder, "rev-parse", f"HEAD:{path}"),
        "path": path,
        "dirty": bool(git(folder, "status", "--porcelain", "--untracked-files=normal", "--", ".")),
    }


def export(folder: Path, dest: Path) -> Path:
    """Write the folder as committed at HEAD to `dest`.

    Running this copy means ignored files, assume-unchanged edits and the like can't
    take part in a run that is attested as this commit. A temporary index is used
    because `git archive` leaves out whatever .gitattributes marks export-ignore.
    """
    top, path = Path(git(folder, "rev-parse", "--show-toplevel")), git(folder, "rev-parse", "--show-prefix").rstrip("/")
    dest.mkdir(parents=True)
    with tempfile.TemporaryDirectory(prefix="eval-attest-index-") as tmp:
        index = Path(tmp) / "index"
        git(top, "read-tree", f"HEAD:{path}", index=index)
        args = ["checkout-index", "-a", "-f", "--ignore-skip-worktree-bits", f"--prefix={dest.resolve()}/"]
        git(top, "-c", "core.autocrlf=false", *args, index=index)
    return dest
