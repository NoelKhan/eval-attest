"""Which code ran: the git commit, and the git tree of the evaluated folder.

The commit names a point in one repository's history. The tree hash depends only
on the folder's contents, so it also matches in a fork or an exported copy.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any


class CodeError(ValueError):
    pass


def git(folder: Path, *args: str) -> str:
    # Inside a git hook GIT_DIR and friends point at another repository.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    try:
        out = subprocess.run(["git", "-C", str(folder), *args], capture_output=True, text=True, env=env)
    except FileNotFoundError:
        raise CodeError("git is not installed") from None
    if out.returncode:
        raise CodeError(f"git {args[0]} failed in {folder}: {out.stderr.strip()[:200]}")
    return out.stdout.strip()


def describe(folder: Path) -> dict[str, Any]:
    path = git(folder, "rev-parse", "--show-prefix").rstrip("/")
    return {
        "commit": git(folder, "rev-parse", "HEAD"),
        "tree": git(folder, "rev-parse", f"HEAD:{path}"),
        "path": path,
        "dirty": bool(git(folder, "status", "--porcelain", "--", ".")),
    }
