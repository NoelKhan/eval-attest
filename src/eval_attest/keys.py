"""Local ed25519 keys. Nothing here prints, logs or returns private key material as text."""

from __future__ import annotations

import os
import stat
import subprocess
from pathlib import Path

from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from . import canonical, code


class KeyFileError(ValueError):
    pass


def key_id(public: Ed25519PublicKey) -> str:
    """SHA-256 of the DER public key."""
    return canonical.sha256(
        public.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    )


def _git_would_commit(path: Path) -> bool:
    holder = next((folder for folder in path.resolve().parents if os.path.lexists(folder / ".git")), None)

    def git(*args: str) -> subprocess.CompletedProcess[bytes]:
        command = ["git", "-C", str(path.parent), *args]
        return subprocess.run(command, capture_output=True, env=code.git_env())

    try:
        top = git("rev-parse", "--show-toplevel")
        if top.returncode == 0:
            # Git passes over a repository it can't recognise and answers for one further out: not the one to ask.
            asked = Path(os.fsdecode(top.stdout.removesuffix(b"\n")))
            nearest = holder is not None and asked.samefile(holder)
            return not nearest or git("check-ignore", "-q", str(path.resolve())).returncode != 0
        if git("rev-parse", "--git-dir").returncode == 0:
            return True  # inside a .git folder or a bare repository
    except FileNotFoundError:
        pass
    # git can't say: no repository, or one it refuses to read, such as another user's. That one could still add the key.
    return holder is not None


def generate(path: Path) -> Path:
    """Write a new private key to `path` (mode 600) and its public key to `path`.pub."""
    path = Path(path)
    public_path = path.with_name(path.name + ".pub")
    for p in (path, public_path):
        if p.exists():
            raise KeyFileError(f"{p} exists; not overwriting a key")
    if not path.parent.is_dir():
        raise KeyFileError(f"no such folder: {path.parent}")
    if _git_would_commit(path):
        raise KeyFileError(
            f"{path} is in a git work tree and not known to be ignored; keep private keys where git can't add them"
        )
    private = Ed25519PrivateKey.generate()
    pem = private.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as fh:
        fh.write(pem)
    public_path.write_bytes(
        private.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    )
    return public_path


def _read(path: Path) -> bytes:
    try:
        return Path(path).read_bytes()
    except OSError as e:
        raise KeyFileError(f"can't read key {path}: {e.strerror}") from None


def load_private(path: Path) -> Ed25519PrivateKey:
    data = _read(path)
    if os.name == "posix" and stat.S_IMODE(os.stat(path).st_mode) & 0o077:
        raise KeyFileError(f"{path} can be read by other users; run chmod 600 on it")
    try:
        key = serialization.load_pem_private_key(data, password=None)
    except (ValueError, TypeError, UnsupportedAlgorithm):
        key = None
    if not isinstance(key, Ed25519PrivateKey):
        raise KeyFileError(f"{path} is not an unencrypted ed25519 private key in PEM form")
    return key


def load_public(path: Path) -> Ed25519PublicKey:
    data = _read(path)
    try:
        key = serialization.load_pem_public_key(data)
    except (ValueError, UnsupportedAlgorithm):
        key = None
    if not isinstance(key, Ed25519PublicKey):
        raise KeyFileError(f"{path} is not an ed25519 public key in PEM form")
    return key
