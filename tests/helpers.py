"""A small signed evaluation built from scratch, with every kind of evidence next to it."""

import shutil
import subprocess
from types import SimpleNamespace

from eval_attest import canonical, dsse, keys
from eval_attest.code import describe
from eval_attest.manifest import build
from eval_attest.statement import build_statement, parse_results


def git(cwd, *args):
    ident = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
    out = subprocess.run(["git", *ident, "-C", str(cwd), *args], check=True, capture_output=True, text=True)
    return out.stdout.strip()


def copy_lra(source, dest):
    shutil.copytree(source, dest, ignore=shutil.ignore_patterns(".git", ".venv", ".data", ".lra", "__pycache__"))


def build_template(tmp):
    """The files on disk. Slow (git), so it is built once and copied for each test."""
    data = tmp / "data"
    data.mkdir()
    (data / "a.txt").write_text("alpha")
    (data / "b.txt").write_text("bravo")
    repo = tmp / "repo"
    (repo / "tool").mkdir(parents=True)
    (repo / "tool" / "eval.py").write_text("print('eval')\n")
    git(repo, "init", "-q")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "one")
    (tmp / "config.json").write_bytes(canonical.dumps({"k": 5}))
    (tmp / "prompt.txt").write_text("Answer from the sources.")
    rows = [{"id": f"case-{i}", "scores": {"hit@1": int(i < 3), "mrr": 1.0 if i < 3 else 0.5}} for i in range(4)]
    (tmp / "results.jsonl").write_bytes(b"".join(canonical.dumps(r) + b"\n" for r in rows))
    keys.generate(tmp / "signer.key")
    return tmp


def load_evaluation(tmp):
    data, repo = tmp / "data", tmp / "repo"
    statement = build_statement(
        evaluator={"name": "toy", "version": "1.0"},
        dataset_name="toy set",
        manifest=build({"data": data}),
        model={"name": "toy-model", "sha256": "ab" * 32},
        prompt=(tmp / "prompt.txt").read_bytes(),
        config=(tmp / "config.json").read_bytes(),
        code=describe(repo / "tool"),
        results=(tmp / "results.jsonl").read_bytes(),
        environment={"python": "3.12.0"},
        started_on="2026-01-01T00:00:00Z",
        finished_on="2026-01-01T00:00:05Z",
    )
    private = keys.load_private(tmp / "signer.key")
    return SimpleNamespace(
        tmp=tmp,
        data=data,
        tool=repo / "tool",
        repo=repo,
        statement=statement,
        private=private,
        public=keys.load_public(tmp / "signer.key.pub"),
        items=parse_results((tmp / "results.jsonl").read_bytes()),
        envelope=sign(statement, private),
    )


def sign(statement, private):
    return dsse.sign(canonical.dumps(statement), private)
