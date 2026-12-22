"""DSSE envelopes (https://github.com/secure-systems-lab/dsse), the signing format in-toto uses."""

from __future__ import annotations

import base64
import binascii
import re
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from . import keys

PAYLOAD_TYPE = "application/vnd.in-toto+json"


class SignatureError(ValueError):
    pass


class KeyMismatch(SignatureError):
    pass


def pae(payload_type: str, payload: bytes) -> bytes:
    """Pre-authentication encoding: the bytes that are signed."""
    kind = payload_type.encode()
    return b"DSSEv1 %d %s %d %s" % (len(kind), kind, len(payload), payload)


def sign(payload: bytes, private: Ed25519PrivateKey) -> dict[str, Any]:
    return {
        "payloadType": PAYLOAD_TYPE,
        "payload": base64.b64encode(payload).decode(),
        "signatures": [
            {
                "keyid": keys.key_id(private.public_key()),
                "sig": base64.b64encode(private.sign(pae(PAYLOAD_TYPE, payload))).decode(),
            }
        ],
    }


def verify(envelope: Any, trusted: Ed25519PublicKey) -> bytes:
    """Return the payload if the trusted key signed it. Nothing in the envelope is believed before that."""
    try:
        payload_type = envelope["payloadType"]
        payload = base64.b64decode(envelope["payload"], validate=True)
        signatures = [(s.get("keyid", ""), base64.b64decode(s["sig"], validate=True)) for s in envelope["signatures"]]
    except (KeyError, TypeError, AttributeError, ValueError, binascii.Error):
        raise SignatureError("not a DSSE envelope") from None
    if payload_type != PAYLOAD_TYPE:
        raise SignatureError(f"unexpected payloadType {payload_type!r}")
    if not signatures:
        raise SignatureError("the envelope has no signature")
    for _, signature in signatures:
        try:
            trusted.verify(signature, pae(payload_type, payload))
            return payload
        except InvalidSignature:
            continue
    # keyid is only a hint. It never makes a signature pass, but it explains the failure.
    # It is also the attacker's text, so only something that looks like a key id is repeated.
    want = keys.key_id(trusted)
    claimed = [k for k, _ in signatures]
    if want not in claimed:
        shown = [k if isinstance(k, str) and re.fullmatch("[0-9a-f]{64}", k) else "(no valid key id)" for k in claimed]
        raise KeyMismatch(f"signed by key {', '.join(shown[:3])}, not by the trusted key {want}")
    raise SignatureError("the signature does not match the payload")
