import hashlib
import json

import pytest

from eval_attest.manifest import ManifestError, build, diff, merkle_root, root_of


def leaf(path, data):
    entry = {"path": path, "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}
    raw = json.dumps(entry, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    return hashlib.sha256(b"\x00" + raw).digest()


def node(left, right):
    return hashlib.sha256(b"\x01" + left + right).digest()


@pytest.fixture
def corpus(tmp_path):
    d = tmp_path / "corpus"
    (d / "sub").mkdir(parents=True)
    (d / "a.txt").write_bytes(b"alpha")
    (d / "b.txt").write_bytes(b"bravo")
    (d / "sub" / "c.txt").write_bytes(b"charlie")
    return d


def test_root_is_an_rfc6962_tree_over_path_size_and_hash(corpus):
    m = build({"corpus": corpus})
    a, b, c = leaf("corpus/a.txt", b"alpha"), leaf("corpus/b.txt", b"bravo"), leaf("corpus/sub/c.txt", b"charlie")
    assert m["root"] == node(node(a, b), c).hex()
    assert (m["fileCount"], m["totalBytes"]) == (3, 17)


def test_odd_leaf_is_not_duplicated():
    # Bitcoin-style trees give [a, b, c] and [a, b, c, c] the same root. RFC 6962 trees do not.
    a, b, c = (hashlib.sha256(x).digest() for x in (b"a", b"b", b"c"))
    assert merkle_root([a, b, c]) != merkle_root([a, b, c, c])


def test_a_single_file_part_is_named_after_the_part_not_the_file(tmp_path):
    f = tmp_path / "whatever.jsonl"
    f.write_bytes(b"x")
    assert build({"cases": f})["files"][0]["path"] == "cases"


@pytest.mark.parametrize("change", ["edit", "rename", "delete", "add"])
def test_any_dataset_change_moves_the_root(corpus, change):
    before = build({"corpus": corpus})["root"]
    if change == "edit":
        (corpus / "a.txt").write_bytes(b"alphb")
    elif change == "rename":
        (corpus / "a.txt").rename(corpus / "aa.txt")
    elif change == "delete":
        (corpus / "a.txt").unlink()
    else:
        (corpus / "d.txt").write_bytes(b"")
    assert build({"corpus": corpus})["root"] != before


def test_os_and_tool_junk_is_left_out(corpus):
    before = build({"corpus": corpus})
    (corpus / ".DS_Store").write_bytes(b"junk")
    (corpus / ".lra").mkdir()
    (corpus / ".lra" / "index.sqlite").write_bytes(b"junk")
    assert build({"corpus": corpus}) == before


def test_symlinks_are_refused(corpus):
    (corpus / "link").symlink_to(corpus / "a.txt")
    with pytest.raises(ManifestError, match="symlink"):
        build({"corpus": corpus})


def test_empty_and_missing_datasets_are_refused(tmp_path):
    (tmp_path / "empty").mkdir()
    with pytest.raises(ManifestError, match="no files"):
        build({"corpus": tmp_path / "empty"})
    with pytest.raises(ManifestError, match="not found"):
        build({"corpus": tmp_path / "nope"})


def test_root_of_recomputes_from_the_listing_and_diff_names_files(corpus):
    old = build({"corpus": corpus})
    assert root_of(old["files"]) == old["root"]
    (corpus / "a.txt").write_bytes(b"changed")
    (corpus / "b.txt").unlink()
    (corpus / "new.txt").write_bytes(b"n")
    assert diff(old, build({"corpus": corpus})) == [
        "added corpus/new.txt",
        "changed corpus/a.txt",
        "removed corpus/b.txt",
    ]
