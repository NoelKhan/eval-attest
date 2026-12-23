"""One test per hole that the second review found, after v1 was published. Each was seen to fail first."""

import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
from helpers import copy_lra, git, sign
from test_lra import LRA, needs_lra, tool  # noqa: F401  (fixture)
from test_verify import detail, evidence, failed

from eval_attest import bundle, code, keys
from eval_attest.card import render
from eval_attest.cli import main
from eval_attest.evaluators import EvaluatorError, lra
from eval_attest.manifest import build, root_of
from eval_attest.verify import Evidence, verify


def signed_with(ev, change):
    statement = copy.deepcopy(ev.statement)
    change(statement["predicate"])
    return statement, sign(statement, ev.private)


def command(ev, *extra, envelope=None):
    """The `verify` command line with full evidence, less what `extra` replaces."""
    (ev.tmp / "a.json").write_text(json.dumps(envelope or ev.envelope))
    given = {
        "--dataset": f"data={ev.data}",
        "--results": ev.tmp / "results.jsonl",
        "--config": ev.tmp / "config.json",
        "--prompt": ev.tmp / "prompt.txt",
        "--model-sha256": "ab" * 32,
        "--code": ev.tool,
    }
    rest = [str(a) for name, value in given.items() if name not in extra for a in (name, value)]
    return ["verify", str(ev.tmp / "a.json"), "--key", str(ev.tmp / "signer.key.pub"), *rest, *map(str, extra)]


# -- the statement -----------------------------------------------------------------


@pytest.mark.parametrize(
    "extra",
    [
        {"successes": 4},
        {"interval": {"method": "wilson", "confidence": 0.95, "low": 0.99, "high": 1.0}},
        {"interval": None},
    ],
    ids=["successes", "interval", "null-interval"],
)
def test_a_mean_cannot_carry_the_fields_of_a_proportion(ev, extra):
    st, env = signed_with(ev, lambda p: p["metrics"][1].update(extra))
    assert st["predicate"]["metrics"][1]["kind"] == "mean"
    checks = verify(env, ev.public, evidence(ev))
    assert failed(checks) == ["statement"]
    assert next(iter(extra)) in detail(checks, "statement")


LABELS = {
    "metric": lambda p, v: p["metrics"][0].update(name=v),
    "dataset": lambda p, v: p["dataset"].update(name=v),
    "model": lambda p, v: p["model"].update(name=v),
    "evaluator": lambda p, v: p["evaluator"].update(name=v),
    "evaluator-version": lambda p, v: p["evaluator"].update(version=v),
    "finished": lambda p, v: p.update(finishedOn=v),
}


@pytest.mark.parametrize("where", LABELS)
def test_no_label_on_the_card_can_hold_terminal_codes(ev, where):
    _, env = signed_with(ev, lambda p: LABELS[where](p, "toy\x1bc"))
    assert failed(verify(env, ev.public, Evidence())) == ["statement"]


@pytest.mark.parametrize(
    "label",
    [
        "a\x9b2J",
        "a\x08",
        "a\u202eb",
        "a\u200b",
        "a ",
        " a",
        "a  b",
        "a\tb",
        "a\u00a0b",
        "a\ufe0f",
        "a\u3164",
        "a\u2800",
    ],
    ids=ascii,
)
def test_a_label_that_displays_as_something_else_is_refused(ev, label):
    _, env = signed_with(ev, lambda p: p["metrics"][0].update(name=label))
    assert failed(verify(env, ev.public, Evidence())) == ["statement"]


@pytest.mark.parametrize("label", ["hit@1", "greenhouse (local-repo-assistant)", "Überprüfung 漢字 🌱"])
def test_ordinary_labels_are_fine(ev, label):
    _, env = signed_with(ev, lambda p: p["dataset"].update(name=label))
    assert failed(verify(env, ev.public, Evidence())) == []


def test_two_metric_names_that_look_the_same_are_refused(ev):
    """An e with an accent can be one character or two, and both show as the same label."""

    def rename(p):
        p["metrics"][0].update(name="caf\u00e9")
        p["metrics"][1].update(name="cafe\u0301")

    _, env = signed_with(ev, rename)
    checks = verify(env, ev.public, Evidence())
    assert failed(checks) == ["statement"]
    assert "share a name" in detail(checks, "statement")


def test_the_card_itself_escapes_terminal_codes(ev):
    st, _ = signed_with(ev, lambda p: p["dataset"].update(name="toy\x1bc\x9b2J\x08"))
    assert all(c.isprintable() for c in render(st, keys.key_id(ev.public)).replace("\n", ""))


# -- the card ----------------------------------------------------------------------


@pytest.mark.parametrize("ending", [b"\r", b"\r\r\n"], ids=ascii)
def test_a_row_hidden_with_a_bare_carriage_return_fails_the_card(ev, ending):
    card = ev.tmp / "card.md"
    card.write_bytes(render(ev.statement, keys.key_id(ev.public)).encode().replace(b"\n| mrr", ending + b"| mrr"))
    assert failed(verify(ev.envelope, ev.public, evidence(ev, card=card))) == ["card"]


# -- results -----------------------------------------------------------------------


def test_scores_that_overflow_when_summed_fail_without_a_traceback(ev):
    big = ev.tmp / "big.jsonl"
    big.write_text('{"id":"a","scores":{"x":1e308}}\n{"id":"b","scores":{"x":1e308}}\n')
    checks = verify(ev.envelope, ev.public, evidence(ev, results=big))
    assert failed(checks) == ["results", "metrics"]
    assert "x" in detail(checks, "metrics")


@pytest.mark.skipif(not os.path.isdir("/dev/fd"), reason="needs /dev/fd")
def test_results_can_come_through_a_pipe(ev):
    """As with --results <(zcat results.jsonl.gz): a second read of the same path finds nothing."""
    reader, writer = os.pipe()
    os.write(writer, (ev.tmp / "results.jsonl").read_bytes())
    os.close(writer)
    try:
        assert failed(verify(ev.envelope, ev.public, evidence(ev, results=Path(f"/dev/fd/{reader}")))) == []
    finally:
        os.close(reader)


# -- the manifest and the command line -----------------------------------------------


@pytest.mark.parametrize(
    "false",
    [{"root": "0" * 64}, {"fileCount": 9999}, {"totalBytes": 10**12}, {"algorithm": "md5"}],
    ids=lambda f: next(iter(f)),
)
def test_a_manifest_that_misdescribes_itself_fails(ev, false):
    checks = verify(ev.envelope, ev.public, evidence(ev, manifest={**build({"data": ev.data}), **false}))
    assert failed(checks) == ["dataset"]
    assert "manifest" in detail(checks, "dataset")


@pytest.mark.parametrize("content", ["null", "[]", "0"])
def test_a_manifest_that_is_not_an_object_is_refused(ev, content, capsys):
    (ev.tmp / "m.json").write_text(content)
    assert main(command(ev, "--manifest", ev.tmp / "m.json")) == 2
    assert "m.json" in capsys.readouterr().err


ENTRY = {"path": "z", "sha256": "0" * 64, "size": 1}


@pytest.mark.parametrize(
    "files",
    [
        [{**ENTRY, "path": 1}, ENTRY],
        [{**ENTRY, "sha256": "x"}],
        [{**ENTRY, "size": -1}],
        [{**ENTRY, "size": True}],
        [ENTRY, {**ENTRY, "size": 2}],
        [{"path": "z", "sha256": "0" * 64}],
        ["z"],
        {"z": 1},
    ],
    ids=["path", "sha256", "negative", "bool", "twice", "no-size", "text", "object"],
)
def test_a_signed_manifest_with_odd_entries_fails_without_a_traceback(ev, files):
    try:
        root, size = root_of(files), sum(f["size"] for f in files)
    except (KeyError, TypeError, ValueError):
        root, size = "0" * 64, 1
    listing = {"algorithm": "rfc6962-sha256", "root": root, "fileCount": len(files), "totalBytes": size, "files": files}
    named = {"merkleRoot": root, "fileCount": len(files), "totalBytes": max(size, 0)}
    _, env = signed_with(ev, lambda p: p["dataset"].update(named))
    checks = verify(env, ev.public, evidence(ev, manifest=listing, card=None))
    assert failed(checks) == ["dataset"]
    assert "not readable" in detail(checks, "dataset")


def test_a_dataset_part_given_twice_is_refused(ev, capsys):
    good = f"data={ev.data}"
    assert main(command(ev, "--dataset", "data=/nonexistent", "--dataset", good)) == 2
    assert "data" in capsys.readouterr().err


def test_sign_refuses_a_bundle_whose_manifest_is_null(ev):
    """null would otherwise count as "no manifest", and go unchecked."""
    (ev.tmp / "statement.json").write_text(json.dumps(ev.statement))
    (ev.tmp / "manifest.json").write_text("null")
    with pytest.raises(bundle.BundleError, match="manifest"):
        bundle.sign(ev.tmp, ev.private)


# -- the code that runs is the code that is attested ---------------------------------


def exported(ev, tmp_path):
    assert code.describe(ev.tool)["dirty"] is False, "git must see nothing wrong"
    return code.export(ev.tool, tmp_path / "copy")


def commit_all(ev):
    git(ev.repo, "add", "-A")
    git(ev.repo, "commit", "-qm", "more")


def test_a_git_filter_cannot_change_the_exported_code(ev, tmp_path):
    (ev.repo / ".git" / "info").mkdir(exist_ok=True)
    (ev.repo / ".git" / "info" / "attributes").write_text("*.py filter=local\n")
    git(ev.repo, "config", "filter.local.smudge", "sed s/eval/edited/")
    git(ev.repo, "config", "filter.local.clean", "sed s/edited/eval/")
    (ev.tool / "eval.py").unlink()
    git(ev.repo, "checkout", "--", ".")
    assert "edited" in (ev.tool / "eval.py").read_text()
    assert (exported(ev, tmp_path) / "eval.py").read_text() == "print('eval')\n"


@pytest.mark.parametrize("attribute", ["ident", "text eol=crlf", "working-tree-encoding=UTF-16"])
def test_no_git_attribute_changes_the_exported_bytes(ev, tmp_path, attribute):
    (ev.tool / "eval.py").write_text("# $Id$\nprint('eval')\n")
    (ev.tool / ".gitattributes").write_text("eval.py export-ignore\n")
    commit_all(ev)
    (ev.repo / ".git" / "info").mkdir(exist_ok=True)
    (ev.repo / ".git" / "info" / "attributes").write_text(f"*.py {attribute}\n")
    copy = code.export(ev.tool, tmp_path / "copy")
    assert (copy / "eval.py").read_bytes() == b"# $Id$\nprint('eval')\n"


def test_a_replace_ref_cannot_change_the_exported_code(ev, tmp_path):
    (ev.tmp / "edited.py").write_text("print('edited')\n")
    edited = git(ev.repo, "hash-object", "-w", str(ev.tmp / "edited.py"))
    git(ev.repo, "replace", git(ev.repo, "rev-parse", "HEAD:tool/eval.py"), edited)
    assert (exported(ev, tmp_path) / "eval.py").read_text() == "print('eval')\n"


@pytest.mark.parametrize("target", ["{outside}", "../../outside", "../shared", "loop/../../.."], ids=str)
def test_a_link_that_leaves_the_evaluated_folder_is_refused(ev, tmp_path, target):
    outside = ev.tmp / "outside"
    for folder in (outside, ev.repo / "shared"):
        folder.mkdir()
        (folder / "mod.py").write_text("x")
    (ev.tool / "loop").symlink_to(".")
    (ev.tool / "src").symlink_to(target.format(outside=outside))
    commit_all(ev)
    with pytest.raises(code.CodeError, match="src"):
        exported(ev, tmp_path)


def test_links_inside_the_folder_and_executable_files_are_kept(ev, tmp_path):
    (ev.tool / "pkg").mkdir()
    (ev.tool / "pkg" / "run é.sh").write_bytes(b"#!/bin/sh\r\n\xff\n\n")
    (ev.tool / "pkg" / "run é.sh").chmod(0o755)
    (ev.tool / "pkg" / "again").symlink_to("../eval.py")
    (ev.tool / "empty").write_bytes(b"")
    commit_all(ev)
    copy = exported(ev, tmp_path)
    assert (copy / "pkg" / "run é.sh").read_bytes() == b"#!/bin/sh\r\n\xff\n\n"
    assert os.access(copy / "pkg" / "run é.sh", os.X_OK) and not os.access(copy / "eval.py", os.X_OK)
    assert os.readlink(copy / "pkg" / "again") == "../eval.py"
    assert (copy / "empty").read_bytes() == b""


def test_a_submodule_in_the_evaluated_folder_is_refused(ev, tmp_path):
    head = git(ev.repo, "rev-parse", "HEAD")
    git(ev.repo, "update-index", "--add", "--cacheinfo", f"160000,{head},tool/sub")
    git(ev.repo, "commit", "-qm", "submodule")
    with pytest.raises(code.CodeError, match="submodule"):
        code.export(ev.tool, tmp_path / "copy")


def test_a_tree_with_a_path_outside_the_folder_is_refused(ev, tmp_path):
    """git add refuses such names, but a tree object can hold them."""
    blob = bytes.fromhex(git(ev.repo, "rev-parse", "HEAD:tool/eval.py"))

    def tree(name, mode, oid):
        raw = subprocess.run(
            ["git", "-C", str(ev.repo), "hash-object", "-t", "tree", "-w", "--stdin", "--literally"],
            input=mode + b" " + name + b"\0" + oid,
            capture_output=True,
            check=True,
        ).stdout
        return bytes.fromhex(raw.decode().strip())

    root = tree(b"tool", b"40000", tree(b"..", b"40000", tree(b"evil.py", b"100644", blob)))
    git(ev.repo, "update-ref", "HEAD", git(ev.repo, "commit-tree", root.hex(), "-m", "evil"))
    with pytest.raises(code.CodeError, match="evil"):
        code.export(ev.tool, tmp_path / "a" / "copy")
    assert not (tmp_path / "a" / "evil.py").exists()


# -- what lra searches is what the manifest lists ------------------------------------


@pytest.fixture
def small(tmp_path):
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    (corpus / "a.md").write_text("The frost alarm rings at 3 degrees.\n")
    (tmp_path / "cases.jsonl").write_text('{"q": "frost alarm", "expect": ["a.md"]}\n')
    return {"corpus": corpus, "cases": tmp_path / "cases.jsonl"}


BLANK_PDF = (
    b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
    b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 99 99]>>endobj\ntrailer<</Root 1 0 R>>\n"
)


@needs_lra
@pytest.mark.parametrize(
    ("name", "content"),
    [
        ("b.md", "The heater starts at 1 degree.\n".encode("utf-16")),
        ("b.md", b"The heater starts at 1 degree.\n" * 80000),
        ("b.pdf", BLANK_PDF),
    ],
    ids=["utf-16", "too-big", "pdf-without-text"],
)
def test_a_file_lra_drops_without_a_word_stops_the_run(tool, small, name, content):  # noqa: F811
    (small["corpus"] / name).write_bytes(content)
    with pytest.raises(EvaluatorError, match=name):
        lra.evaluate(tool, **small)


@needs_lra
def test_an_empty_file_does_not_stop_the_run(tool, small):  # noqa: F811
    (small["corpus"] / "empty.md").write_text("\n")
    assert lra.evaluate(tool, **small).items[0]["rank"] == 1


@needs_lra
def test_temporary_files_inside_the_dataset_are_refused(tool, small, tmp_path, monkeypatch, capsys):  # noqa: F811
    """lra would index the exported code and score it as part of the corpus."""
    inside = small["corpus"] / "tmp"
    inside.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(inside))
    args = [f"--{name}={path}" for name, path in small.items()]
    assert main(["run", "lra-bm25", "--lra", str(tool), "--out", str(tmp_path / "out"), *args]) == 2
    assert "TMPDIR" in capsys.readouterr().err


@needs_lra
def test_temporary_files_inside_the_dataset_are_found_under_another_spelling(tool, small, monkeypatch):  # noqa: F811
    """Where case is ignored, as on most Macs, two different paths can be one folder."""
    (small["corpus"] / "tmp").mkdir()
    other = small["corpus"].with_name("CORPUS") / "tmp"
    if not other.exists():
        pytest.skip("this disk tells upper case from lower case")
    monkeypatch.setattr(tempfile, "tempdir", str(other))
    with pytest.raises(EvaluatorError, match="TMPDIR"):
        lra.evaluate(tool, **small)


# -- keys ----------------------------------------------------------------------------


def test_keygen_looks_at_the_repository_that_holds_the_key(ev, monkeypatch):
    """A git hook can export a GIT_DIR of another repository, which may ignore every key."""
    other = ev.tmp / "other"
    git(ev.tmp, "init", "-q", str(other))
    (other / ".git" / "info").mkdir(exist_ok=True)
    (other / ".git" / "info" / "exclude").write_text("*\n")
    for value in (other / ".git", "/nonexistent"):
        monkeypatch.setenv("GIT_DIR", str(value))
        with pytest.raises(keys.KeyFileError, match="git"):
            keys.generate(ev.repo / "new.key")
    assert not (ev.repo / "new.key").exists()


@pytest.mark.parametrize(("name", "content"), [("config", "[broken\n"), ("HEAD", None)])
def test_keygen_refuses_when_git_cannot_say(ev, name, content):
    """As when git calls the owner dubious: the repository is there, and may add the key later."""
    broken = ev.repo / ".git" / name
    broken.write_text(content) if content else broken.unlink()
    with pytest.raises(keys.KeyFileError, match="git"):
        keys.generate(ev.repo / "new.key")
    assert not (ev.repo / "new.key").exists()


def test_keygen_does_not_take_an_outer_repositorys_word(ev):
    """Git passes over a repository it can't recognise, and answers for the one around it."""
    git(ev.tmp, "init", "-q", "outer")
    (ev.tmp / "outer" / ".git" / "info").mkdir(exist_ok=True)
    (ev.tmp / "outer" / ".git" / "info" / "exclude").write_text("*\n")
    keys.generate(ev.tmp / "outer" / "ignored.key")
    inner = ev.tmp / "outer" / "inner"
    (inner / ".git").mkdir(parents=True)
    with pytest.raises(keys.KeyFileError, match="git"):
        keys.generate(inner / "new.key")
    assert not (inner / "new.key").exists()


def test_keygen_without_git_still_sees_the_repository(ev, monkeypatch):
    monkeypatch.setenv("PATH", str(ev.data))
    # The temporary folder can itself be inside a repository, as in this monorepo's pre-push check.
    exists, here = os.path.lexists, ev.tmp.resolve()
    monkeypatch.setattr(os.path, "lexists", lambda p: Path(p).is_relative_to(here) and exists(p))
    with pytest.raises(keys.KeyFileError, match="git"):
        keys.generate(ev.repo / "new.key")
    keys.generate(ev.tmp / "fine.key")


# -- the project's own scripts never write to the caller's files -----------------------


def test_the_lra_copy_shares_nothing_with_a_linked_worktree(tmp_path):
    """There .git is a file naming the real repository, so a copy of it would share its index."""
    source = tmp_path / "wt"
    (source / "src").mkdir(parents=True)
    (source / "src" / "a.py").write_text("x")
    (source / ".git").write_text("gitdir: /somewhere/.git/worktrees/wt\n")
    copy_lra(source, tmp_path / "copy")
    assert os.listdir(tmp_path / "copy") == ["src"]


@needs_lra
def test_e2e_does_not_write_through_a_linked_folder(tmp_path):
    """Its tampering must land in its own copy, not in data that `examples` or `src` links to."""
    linked, real = tmp_path / "linked", tmp_path / "real"
    linked.mkdir()
    for name in ("src", "examples"):
        shutil.copytree(LRA / name, real / name, ignore=shutil.ignore_patterns("__pycache__", ".lra"))
        (linked / name).symlink_to(real / name)
    before = build({"real": real})
    here = Path(__file__).resolve().parents[1]
    done = subprocess.run(
        ["bash", "ci/e2e.sh", sys.executable, str(tmp_path / "out"), str(linked)], cwd=here, capture_output=True
    )
    assert build({"real": real}) == before
    assert done.returncode == 0, done.stdout.decode()
