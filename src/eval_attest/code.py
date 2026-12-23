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


def git_env() -> dict[str, str]:
    """The caller's environment, less what makes git look elsewhere: a git hook sets GIT_DIR and friends."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    # A replace ref makes git show other content under the original hash.
    return env | {"GIT_NO_REPLACE_OBJECTS": "1"}


def _git(folder: Path, *args: str, stdin: bytes = b"") -> bytes:
    try:
        out = subprocess.run(["git", "-C", str(folder), *args], input=stdin, capture_output=True, env=git_env())
    except FileNotFoundError:
        raise CodeError("git is not installed") from None
    if out.returncode:
        why = out.stderr.decode(errors="replace").strip()[:200]
        raise CodeError(f"git {' '.join(args)[:60]} failed in {folder}: {why}")
    return out.stdout


def git(folder: Path, *args: str) -> str:
    return os.fsdecode(_git(folder, *args)).strip()


def describe(folder: Path) -> dict[str, Any]:
    path = git(folder, "rev-parse", "--show-prefix").rstrip("/")
    return {
        "commit": git(folder, "rev-parse", "HEAD"),
        "tree": git(folder, "rev-parse", f"HEAD:{path}"),
        "path": path,
        "dirty": bool(git(folder, "status", "--porcelain", "--untracked-files=normal", "--", ".")),
    }


def _entries(folder: Path) -> list[tuple[str, str, str]]:
    """(mode, blob, path) of everything in the folder's tree at HEAD."""
    path = git(folder, "rev-parse", "--show-prefix").rstrip("/")
    listing = _git(folder, "ls-tree", "-r", "-z", "--full-tree", f"HEAD:{path}")
    entries = []
    for line in listing.split(b"\0")[:-1]:
        about, _, name = line.partition(b"\t")
        mode, _, oid = about.decode().split(" ")
        entries.append((mode, oid, os.fsdecode(name)))
    return entries


def _blobs(folder: Path, oids: list[str]) -> list[bytes]:
    """The stored bytes, without the filters and line-ending rules that a checkout applies."""
    data = _git(folder, "cat-file", "--batch", stdin="".join(f"{oid}\n" for oid in oids).encode())
    blobs, at = [], 0
    for oid in oids:
        end = data.index(b"\n", at)
        header = data[at:end].decode().split(" ")
        if header[:2] != [oid, "blob"]:
            raise CodeError(f"git can't read {oid} in {folder}")
        start, at = end + 1, end + 1 + int(header[2]) + 1  # each blob is followed by a new line
        blobs.append(data[start : at - 1])
    return blobs


def export(folder: Path, dest: Path) -> Path:
    """Write the folder as committed at HEAD to `dest`, byte for byte.

    Running this copy means ignored files, assume-unchanged edits, git filters, replace refs
    and links to files elsewhere can't take part in a run that is attested as this commit.
    """
    entries = _entries(folder)
    for mode, _, name in entries:
        if mode == "160000":
            raise CodeError(f"{name} is a submodule, and the attested tree does not hold its files")
        if {"", ".", ".."} & set(name.split("/")):
            raise CodeError(f"{name} is not a path inside the evaluated folder")
    dest.mkdir(parents=True)
    links = []
    for (mode, _, name), data in zip(entries, _blobs(folder, [oid for _, oid, _ in entries]), strict=True):
        path = dest / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if mode == "120000":
            links.append((path, name, data))
            continue
        with path.open("xb") as fh:  # x: two names can be one file where case is ignored
            fh.write(data)
        path.chmod(0o755 if mode == "100755" else 0o644)
    # Links come last, so no file is written through one.
    for path, _, data in links:
        path.symlink_to(os.fsdecode(data))
    inside = Path(os.path.realpath(dest))
    for path, name, _ in links:
        if not Path(os.path.realpath(path)).is_relative_to(inside):
            raise CodeError(
                f"{name} links to a file outside the evaluated folder, which the attested tree does not hold"
            )
    return dest
