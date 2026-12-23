"""Merkle manifest of a dataset: which files, how big, which bytes.

A dataset is one or more named parts, each a folder or a single file, such as
`corpus` (a folder) and `cases` (the labels). The tree follows RFC 6962: leaves
and inner nodes are hashed with different prefixes, and an odd node is carried
up instead of duplicated. The leaves are sorted by path, so the root does not
depend on the file system's order.

The listing holds file names and sizes, so it is as private as the dataset.
Only the root, the file count and the total size go into an attestation.
"""

from __future__ import annotations

import hashlib
import os
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from . import canonical

ALGORITHM = "rfc6962-sha256"
# Left out of every manifest. Documented in docs/predicate.md: an evaluator that reads these is not covered.
IGNORED = frozenset({".DS_Store", ".git", ".lra", "__pycache__"})


class ManifestError(ValueError):
    pass


def _hash_file(path: Path) -> tuple[str, int]:
    digest, size = hashlib.sha256(), 0
    with path.open("rb") as fh:
        while block := fh.read(1 << 20):
            digest.update(block)
            size += len(block)
    return digest.hexdigest(), size


def _walk(name: str, root: Path) -> list[tuple[str, Path]]:
    if root.is_symlink():
        raise ManifestError(f"{name}: {root} is a symlink; point at the real path")
    if root.is_file():
        return [(name, root)]
    if not root.is_dir():
        raise ManifestError(f"{name}: {root} not found")
    found = []

    def unreadable(e: OSError) -> None:
        raise ManifestError(f"{name}: can't read {e.filename}: {e.strerror}")

    for folder, dirs, files in os.walk(root, onerror=unreadable):
        dirs[:] = [d for d in dirs if d not in IGNORED]
        for entry in dirs + [f for f in files if f not in IGNORED]:
            path = Path(folder) / entry
            rel = f"{name}/{path.relative_to(root).as_posix()}"
            if path.is_symlink():
                raise ManifestError(f"{rel} is a symlink; its target would not be covered")
            if path.is_file():
                found.append((rel, path))
            elif not path.is_dir():
                raise ManifestError(f"{rel} is not a regular file")
    return found


def merkle_root(leaves: Sequence[bytes]) -> bytes:
    if len(leaves) == 1:
        return leaves[0]
    split = 1
    while split * 2 < len(leaves):
        split *= 2
    return hashlib.sha256(b"\x01" + merkle_root(leaves[:split]) + merkle_root(leaves[split:])).digest()


def root_of(files: Sequence[Mapping[str, Any]]) -> str:
    if not files:
        raise ManifestError("no files in the dataset")
    return merkle_root([hashlib.sha256(b"\x00" + canonical.dumps(dict(f))).digest() for f in files]).hex()


def _summary(files: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    return {
        "algorithm": ALGORITHM,
        "root": root_of(files),
        "fileCount": len(files),
        "totalBytes": sum(f["size"] for f in files),
    }


def build(parts: Mapping[str, Path]) -> dict[str, Any]:
    files = []
    for name, root in parts.items():
        if not name or "/" in name:
            raise ManifestError(f"bad part name: {name!r}")
        for rel, path in _walk(name, Path(root)):
            digest, size = _hash_file(path)
            files.append({"path": rel, "sha256": digest, "size": size})
    files.sort(key=lambda f: f["path"].encode())
    return {**_summary(files), "files": files}


def _is_entry(f: Any) -> bool:
    return (
        isinstance(f, dict)
        and isinstance(f.get("path"), str)
        and isinstance(f.get("sha256"), str)
        and re.fullmatch("[0-9a-f]{64}", f["sha256"]) is not None
        and type(f.get("size")) is int
        and f["size"] >= 0
    )


def check(listing: Mapping[str, Any]) -> None:
    """Refuse a manifest that `build` could not have written, or whose summary disagrees with its files."""
    files = listing.get("files")
    if not isinstance(files, list) or not files or not all(_is_entry(f) for f in files):
        raise ManifestError("the manifest is not readable")
    if len({f["path"] for f in files}) != len(files):
        raise ManifestError("the manifest is not readable: it lists a file twice")
    for field, value in _summary(files).items():
        if listing.get(field) != value:
            raise ManifestError(f"the manifest's {field} is {listing.get(field)}, but its files give {value}")


def diff(old: Mapping[str, Any], new: Mapping[str, Any]) -> list[str]:
    """What changed between two manifests, by file name."""
    a = {f["path"]: f for f in old["files"]}
    b = {f["path"]: f for f in new["files"]}
    return (
        [f"added {p}" for p in sorted(b.keys() - a.keys())]
        + [f"changed {p}" for p in sorted(a.keys() & b.keys()) if a[p] != b[p]]
        + [f"removed {p}" for p in sorted(a.keys() - b.keys())]
    )
