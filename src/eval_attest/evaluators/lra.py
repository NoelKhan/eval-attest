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

# Runs inside lra's own package: argv is the corpus, the index, the cases and k.
PER_ITEM = """
import argparse, json, sqlite3, sys
from pathlib import Path
from local_repo_assistant import __version__
from local_repo_assistant.cli import Session
from local_repo_assistant.evaluate import load_cases, run
root, index, cases, k = sys.argv[1:]
session = Session(argparse.Namespace(root=root, index=index))
if session.index.embed_model:
    raise SystemExit("the index holds embeddings; expected BM25 only")
found = run(load_cases(Path(cases)), lambda q, n: [h.chunk for h in session.search(q, n)], int(k))
print(json.dumps({"version": __version__, "sqlite": sqlite3.sqlite_version,
                  "items": [{"rank": r.rank, "top": r.top} for r in found]}))
"""


def _python(tool: Path, args: Sequence[str], cache: Path) -> str:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("LRA_", "PYTHON"))}
    env |= {"PYTHONPATH": str(tool / "src"), "PYTHONPYCACHEPREFIX": str(cache), "PYTHONHASHSEED": "0"}
    out = subprocess.run([sys.executable, *args], capture_output=True, text=True, env=env)
    if out.returncode:
        raise EvaluatorError(f"local-repo-assistant failed: {out.stderr.strip()[-400:]}")
    return out.stdout


def _pdftotext(corpus: Path) -> str | None:
    if not any(corpus.rglob("*.pdf")):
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


def evaluate(tool: Path, corpus: Path | None = None, cases: Path | None = None, k: int = 5) -> Run:
    if k < 1:
        raise EvaluatorError("k must be at least 1")
    tool = Path(tool).resolve()
    if not (tool / "src" / "local_repo_assistant" / "evaluate.py").is_file():
        raise EvaluatorError(f"{tool} is not a local-repo-assistant checkout")
    parts = {name: Path(p).resolve() for name, p in dataset(tool, corpus, cases).items()}
    root, questions = str(parts["corpus"]), str(parts["cases"])
    pdftotext = _pdftotext(parts["corpus"])
    with tempfile.TemporaryDirectory(prefix="eval-attest-") as tmp:
        index, cache = str(Path(tmp) / "index.sqlite"), Path(tmp) / "pycache"  # never inside the dataset
        cli = ["-m", "local_repo_assistant.cli"]
        _python(tool, [*cli, "index", root, "--index", index, "--lexical-only"], cache)
        where = ["eval", "-C", root, "--index", index, "--no-update", "-k", str(k), "--json", questions]
        reported = json.loads(_python(tool, [*cli, *where], cache))
        raw = json.loads(_python(tool, ["-c", PER_ITEM, root, index, questions, str(k)], cache))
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
        kinds={f"hit@{c}": "proportion" for c in cutoffs} | {"mrr": "mean"},
        config={"evaluator": "lra-bm25", "retriever": "bm25", "embeddings": False, "k": k},
        environment=environment,
        reported=reported,
    )
