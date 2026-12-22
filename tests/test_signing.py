import base64
import json
import os
import stat
import subprocess

import pytest

from eval_attest import dsse, keys


@pytest.fixture
def pair(tmp_path):
    keys.generate(tmp_path / "k.key")
    return keys.load_private(tmp_path / "k.key"), keys.load_public(tmp_path / "k.key.pub")


def test_pae_matches_the_dsse_spec_example():
    assert dsse.pae("http://example.com/HelloWorld", b"hello world") == (
        b"DSSEv1 29 http://example.com/HelloWorld 11 hello world"
    )


def test_round_trip(pair):
    private, public = pair
    env = dsse.sign(b'{"a":1}', private)
    assert env["payloadType"] == "application/vnd.in-toto+json"
    assert env["signatures"][0]["keyid"] == keys.key_id(public)
    assert dsse.verify(env, public) == b'{"a":1}'


def test_changed_payload_fails_as_a_signature_error(pair):
    env = dsse.sign(b'{"a":1}', pair[0])
    env["payload"] = base64.b64encode(b'{"a":2}').decode()
    with pytest.raises(dsse.SignatureError, match="does not match"):
        dsse.verify(env, pair[1])


def test_changed_signature_fails(pair):
    env = dsse.sign(b"{}", pair[0])
    raw = bytearray(base64.b64decode(env["signatures"][0]["sig"]))
    raw[0] ^= 1
    env["signatures"][0]["sig"] = base64.b64encode(bytes(raw)).decode()
    with pytest.raises(dsse.SignatureError, match="does not match"):
        dsse.verify(env, pair[1])


def test_changed_payload_type_fails(pair):
    env = dsse.sign(b"{}", pair[0])
    env["payloadType"] = "text/plain"
    with pytest.raises(dsse.SignatureError, match="payloadType"):
        dsse.verify(env, pair[1])


def test_another_key_fails_as_a_key_error_naming_both(pair, tmp_path):
    keys.generate(tmp_path / "other.key")
    other = keys.load_private(tmp_path / "other.key")
    env = dsse.sign(b"{}", other)
    with pytest.raises(dsse.KeyMismatch) as e:
        dsse.verify(env, pair[1])
    assert keys.key_id(pair[1]) in str(e.value) and keys.key_id(other.public_key()) in str(e.value)


def test_forged_keyid_does_not_help(pair, tmp_path):
    keys.generate(tmp_path / "other.key")
    env = dsse.sign(b"{}", keys.load_private(tmp_path / "other.key"))
    env["signatures"][0]["keyid"] = keys.key_id(pair[1])
    with pytest.raises(dsse.SignatureError):
        dsse.verify(env, pair[1])


@pytest.mark.parametrize(
    "env", [{}, [], {"payloadType": "application/vnd.in-toto+json", "payload": "!", "signatures": []}]
)
def test_malformed_envelopes_are_signature_errors(env, pair):
    with pytest.raises(dsse.SignatureError):
        dsse.verify(env, pair[1])


def test_private_key_is_owner_only_and_never_overwritten(tmp_path):
    path = tmp_path / "k.key"
    keys.generate(path)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    before = path.read_bytes()
    with pytest.raises(keys.KeyFileError, match="exists"):
        keys.generate(path)
    assert path.read_bytes() == before


def test_loosely_permissioned_private_key_is_refused(tmp_path):
    path = tmp_path / "k.key"
    keys.generate(path)
    os.chmod(path, 0o644)
    with pytest.raises(keys.KeyFileError, match="chmod 600"):
        keys.load_private(path)


def test_key_errors_do_not_echo_file_contents(tmp_path):
    path = tmp_path / "bad.key"
    path.write_text("-----BEGIN PRIVATE KEY-----\nc2VjcmV0LW1hcmtlcg==\n-----END PRIVATE KEY-----\n")
    os.chmod(path, 0o600)
    with pytest.raises(keys.KeyFileError) as e:
        keys.load_private(path)
    assert "c2VjcmV0" not in str(e.value) and "secret-marker" not in str(e.value)


def test_private_key_is_not_accepted_as_the_public_one(tmp_path):
    keys.generate(tmp_path / "k.key")
    with pytest.raises(keys.KeyFileError, match="public key"):
        keys.load_public(tmp_path / "k.key")


def test_generate_refuses_a_path_git_would_commit(tmp_path, clean_git_env):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    with pytest.raises(keys.KeyFileError, match="git"):
        keys.generate(tmp_path / "k.txt")
    assert not (tmp_path / "k.txt").exists()
    (tmp_path / ".gitignore").write_text("*.key\n")
    keys.generate(tmp_path / "k.key")
    assert (tmp_path / "k.key").exists()


def test_envelope_is_plain_json(pair):
    json.dumps(dsse.sign(b"{}", pair[0]))
