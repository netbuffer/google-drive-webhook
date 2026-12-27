"""私有 job bundle 的认证加密。

本模块刻意开源：算法是公开标准，安全性完全来自存放在 GitHub Secrets 中的
256 位密钥，而不依赖代码保密。

bundle 线格式（对以下字节做 base64）：
    MAGIC(4) | VERSION(1) | NONCE(12) | AES-256-GCM(密文 || 标签(16))
"""

from __future__ import annotations

import base64
import json
import secrets
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .errors import BundleError

MAGIC = b"GDW1"
VERSION = 1
NONCE_LEN = 12
KEY_LEN = 32
AAD = b"gdw-job-bundle-v1"


def generate_key_b64() -> str:
    """生成新的 256 位密钥，返回 base64 字符串（用于 secrets.JOB_BUNDLE_KEY）。"""
    return base64.b64encode(secrets.token_bytes(KEY_LEN)).decode("ascii")


def decode_key(key_b64: str) -> bytes:
    try:
        # 容忍 Windows 文本文件复制时带入的换行/首尾空白（validate=True 不接受 \r\n）
        key = base64.b64decode(key_b64.strip(), validate=True)
    except Exception as exc:
        raise BundleError("JOB_BUNDLE_KEY is not valid base64") from exc
    if len(key) != KEY_LEN:
        raise BundleError(f"JOB_BUNDLE_KEY must decode to {KEY_LEN} bytes")
    return key


def encrypt_bundle(plaintext: bytes, key: bytes, aad: bytes = AAD) -> str:
    """加密明文，返回可直接存入 GitHub Secrets 的 base64 密文。"""
    if len(key) != KEY_LEN:
        raise BundleError("encryption key must be 32 bytes")
    nonce = secrets.token_bytes(NONCE_LEN)
    ciphertext = AESGCM(key).encrypt(nonce, plaintext, aad)
    raw = MAGIC + bytes([VERSION]) + nonce + ciphertext
    return base64.b64encode(raw).decode("ascii")


def decrypt_bundle(token: str, key: bytes, aad: bytes = AAD) -> bytes:
    """校验魔数/版本/认证标签并返回明文；失败时抛出 BundleError。"""
    try:
        raw = base64.b64decode(token.strip(), validate=True)
    except Exception as exc:
        raise BundleError("JOB_BUNDLE is not valid base64") from exc
    if len(raw) < len(MAGIC) + 1 + NONCE_LEN + 16:
        raise BundleError("JOB_BUNDLE is truncated")
    if raw[:4] != MAGIC or raw[4] != VERSION:
        raise BundleError("JOB_BUNDLE header mismatch")
    nonce = raw[5 : 5 + NONCE_LEN]
    ciphertext = raw[5 + NONCE_LEN :]
    try:
        return AESGCM(key).decrypt(nonce, ciphertext, aad)
    except InvalidTag as exc:
        raise BundleError("JOB_BUNDLE authentication failed (wrong key or tampered)") from exc


def pack_json(obj: dict[str, Any], key: bytes) -> str:
    return encrypt_bundle(
        json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), key
    )


def unpack_json(token: str, key: bytes) -> dict[str, Any]:
    try:
        obj = json.loads(decrypt_bundle(token, key).decode("utf-8"))
    except BundleError:
        raise
    except Exception as exc:
        raise BundleError("decrypted bundle is not valid UTF-8 JSON") from exc
    if not isinstance(obj, dict):
        raise BundleError("decrypted bundle must be a JSON object")
    return obj
