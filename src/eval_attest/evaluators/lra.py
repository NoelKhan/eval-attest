"""local-repo-assistant's retrieval eval (`lra eval`) with BM25 only, so no model is involved.

`lra eval` prints totals but no per-question results. This wrapper asks lra's own
evaluate.run() for the ranks, against the same index, and then refuses to go on
unless the totals computed from them equal what `lra eval --json` printed.
"""

from __future__ import annotations

import json
import math
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from . import EvaluatorError, Run

CORPUS = "examples/corpus/greenhouse"
CASES = "examples/eval/greenhouse.jsonl"

# Runs inside lra's own package: argv is the corpus, the index, the cases, k and the source folder.
PER_ITEM = """
import argparse, json, sqlite3, sys
from pathlib import Path
from local_repo_assistant import __version__
from local_repo_assistant.cli import Session
from local_repo_assistant.evaluate import load_cases, run
from local_repo_assistant.loader import iter_files
root, index, cases, k, source = sys.argv[1:]
session = Session(argparse.Namespace(root=root, index=index))
if session.index.embed_model:
    raise SystemExit("the index holds embeddings; expected BM25 only")
if not Path(sys.modules["local_repo_assistant"].__file__).resolve().is_relative_to(Path(source).resolve()):
    raise SystemExit("another local_repo_assistant was imported")
searched = {row[0] for row in session.index.db.execute("SELECT DISTINCT path FROM chunks")}
base = Path(root).resolve()
dropped = [p for p in iter_files(base) if p.relative_to(base).as_posix() not in searched and p.read_bytes().strip()]
found = run(load_cases(Path(cases)), lambda q, n: [h.chunk for h in session.search(q, n)], int(k))
print(json.dumps({"version": __version__, "sqlite": sqlite3.sqlite_version,
                  "dropped": [p.relative_to(base).as_posix() for p in dropped],
                  "items": [{"rank": r.rank, "top": r.top} for r in found]}))
"""


def _python(source: Path, args: Sequence[str], tmp: Path) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("LRA_", "PYTHON"))}
    env |= {"PYTHONPATH": str(source), "PYTHONPYCACHEPREFIX": str(tmp / "pycache"), "PYTHONHASHSEED": "0"}
    env["PYTHONUTF8"] = "1"  # lra reads the questions in the locale's encoding
    # Python looks for modules in the current folder first, so it must not be the caller's.
    out = subprocess.run([sys.executable, *args], capture_output=True, encoding="utf-8", env=env, cwd=tmp)
    if out.returncode:
        raise EvaluatorError(f"local-repo-assistant failed: {out.stderr.strip()[-400:]}")
    return out


def _pdftotext(corpus: Path) -> str | None:
    if not any(p.suffix.lower() == ".pdf" for p in corpus.rglob("*")):  # as lra decides it
        return None
    exe = shutil.which("pdftotext")
    if not exe:
        raise EvaluatorError("the corpus has PDFs and pdftotext (poppler) is missing, so lra would skip them quietly")
    version = subprocess.run([exe, "-v"], capture_output=True, text=True)
    found = re.search(r"version (\S+)", version.stderr + version.stdout)
    return found.group(1) if found else "unknown"


def cross_check(items: Sequence[Mapping[str, Any]], reported: Mapping[str, float]) -> None:
    if reported.get("questions") != len(items):
        raise EvaluatorError(f"lra eval reported {reported.get('questions')} questions, the items are {len(items)}")
    for name in items[0]["scores"]:
        mine = math.fsum(i["scores"][name] for i in items) / len(items)
        if not math.isclose(mine, reported.get(name, math.nan), rel_tol=0, abs_tol=1e-12):
            raise EvaluatorError(f"lra eval reported {name} {reported.get(name)}, the items give {mine}")


def dataset(tool: Path, corpus: Path | None = None, cases: Path | None = None) -> dict[str, Path]:
    return {"corpus": corpus or tool / CORPUS, "cases": cases or tool / CASES}


def evaluate(
    tool: Path, corpus: Path | None = None, cases: Path | None = None, k: int = 5, source: Path | None = None
) -> Run:
    """Score the corpus with the code in `source` (default: the checkout's own src folder)."""
    if k < 1:
        raise EvaluatorError("k must be at least 1")
    tool = Path(tool).resolve()
    if not (tool / "src" / "local_repo_assistant" / "evaluate.py").is_file():
        raise EvaluatorError(f"{tool} is not a local-repo-assistant checkout")
    parts = {name: Path(p).resolve() for name, p in dataset(tool, corpus, cases).items()}
    source = Path(source).resolve() if source else tool / "src"
    root, questions = str(parts["corpus"]), str(parts["cases"])
    pdftotext = _pdftotext(parts["corpus"])
    with tempfile.TemporaryDirectory(prefix="eval-attest-") as tmp:
        work = Path(tmp).resolve()
        # lra would score the index and the exported code as documents. Not a comparison of path
        # names: where case is ignored, one folder has many.
        if any(parts["corpus"].samefile(folder) for folder in work.parents):
            raise EvaluatorError(f"temporary files would go inside the corpus, to {work}; set TMPDIR to another folder")
        index = str(work / "index.sqlite")
        cli = ["-m", "local_repo_assistant.cli"]
        log = _python(source, [*cli, "index", root, "--index", index, "--lexical-only"], work).stderr
        if "; skipped " in log:
            raise EvaluatorError(f"lra could not read part of the corpus: {log.strip()[-300:]}")
        where = ["eval", "-C", root, "--index", index, "--no-update", "-k", str(k), "--json", questions]
        reported = json.loads(_python(source, [*cli, *where], work).stdout)
        raw = json.loads(_python(source, ["-c", PER_ITEM, root, index, questions, str(k), str(source)], work).stdout)
    if raw["dropped"]:  # too big, binary, UTF-16, or a PDF without text: lra leaves these out and logs nothing
        raise EvaluatorError(f"lra leaves out part of the corpus: {', '.join(raw['dropped'][:5])}")
    cutoffs = sorted({c for c in (1, 3, k) if c <= k})  # lra also prints hit@3 for k=1, from one passage
    items = [
        {
            "id": f"case-{n:03d}",
            "rank": r["rank"],
            "top": r["top"],
            "scores": {f"hit@{c}": int(bool(r["rank"]) and r["rank"] <= c) for c in cutoffs}
            | {"mrr": 1 / r["rank"] if r["rank"] else 0.0},
        }
        for n, r in enumerate(raw["items"], 1)
    ]
    if not items:
        raise EvaluatorError("the test set has no questions")
    cross_check(items, reported)
    environment = {"python": platform.python_version(), "sqlite": raw["sqlite"], "system": platform.system()}
    if pdftotext:
        environment["pdftotext"] = pdftotext
    return Run(
        evaluator={"name": "local-repo-assistant eval", "version": raw["version"]},
        dataset_name=f"{parts['corpus'].name} (local-repo-assistant)",
        items=items,
        config={"evaluator": "lra-bm25", "retriever": "bm25", "embeddings": False, "k": k},
        environment=environment,
        reported=reported,
    )
