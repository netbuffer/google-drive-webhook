import base64

import pytest

from src.crypto import (
    decode_key,
    decrypt_bundle,
    encrypt_bundle,
    generate_key_b64,
    pack_json,
    unpack_json,
)
from src.errors import BundleError


def test_key_roundtrip():
    key_b64 = generate_key_b64()
    key = decode_key(key_b64)
    assert len(key) == 32
    assert base64.b64encode(key).decode("ascii") == key_b64


def test_key_tolerates_crlf_from_windows_file():
    key_b64 = generate_key_b64()
    assert decode_key(key_b64 + "\r\n") == decode_key(key_b64)


def test_json_bundle_roundtrip():
    key = decode_key(generate_key_b64())
    payload = {"config": {"query": "name contains '报表'"}, "secrets": {"token": "s3cr3t"}}
    token = pack_json(payload, key)
    assert unpack_json(token, key) == payload


def test_wrong_key_fails():
    key1 = decode_key(generate_key_b64())
    key2 = decode_key(generate_key_b64())
    token = encrypt_bundle(b"hello", key1)
    with pytest.raises(BundleError, match="authentication failed"):
        decrypt_bundle(token, key2)


def test_tampered_ciphertext_fails():
    key = decode_key(generate_key_b64())
    raw = bytearray(base64.b64decode(encrypt_bundle(b"hello", key)))
    raw[-1] ^= 0x01
    with pytest.raises(BundleError, match="authentication failed"):
        decrypt_bundle(base64.b64encode(bytes(raw)).decode("ascii"), key)


def test_bad_header_fails():
    key = decode_key(generate_key_b64())
    raw = b"XXXX" + base64.b64decode(encrypt_bundle(b"hello", key))[4:]
    with pytest.raises(BundleError, match="header mismatch"):
        decrypt_bundle(base64.b64encode(raw).decode("ascii"), key)
