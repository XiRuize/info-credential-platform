"""C1 规范化与哈希 —— 凭证内核。

约定（README 第六节 / 设计说明第四节）：
- 哈希前必须先做 JCS（RFC 8785）规范化，否则同内容不同字段顺序会算出不同哈希；
- 哈希一律 SHA-256，输出格式 ``sha256:<64位小写hex>``；
- ID 一律 ULID（Crockford Base32，26 字符）。

JCS 的实际规范化委托给 PyPI ``rfc8785`` 包（MIT 许可），
本模块保留薄封装，便于：① 集中做 float/NaN 域检查的错误翻译；
② 若未来替换实现，调用方不受影响。
"""

from __future__ import annotations

import hashlib
import json
import re
import struct
from typing import Any, Final

import rfc8785

__all__ = [
    "canonicalize",
    "canonicalize_bytes",
    "sha256_of_canonical",
    "format_hash",
    "is_valid_hash",
    "HASH_PREFIX",
    "CanonicalizationError",
]

HASH_PREFIX: Final = "sha256:"
_HASH_RE: Final = re.compile(r"^sha256:[0-9a-f]{64}$")


class CanonicalizationError(ValueError):
    """输入含 NaN/Infinity 等非法 JSON 值，或整数超出安全范围。"""


def canonicalize_bytes(value: Any) -> bytes:
    """JCS 规范化，返回 UTF-8 字节流。这是签发与验签的公共入口。"""
    try:
        return rfc8785.dumps(value)
    except (rfc8785.CanonicalizationError, ValueError) as exc:
        raise CanonicalizationError(f"JCS 规范化失败: {exc}") from exc


def canonicalize(value: Any) -> str:
    """JCS 规范化，返回字符串。"""
    return canonicalize_bytes(value).decode("utf-8")


def format_hash(digest: bytes) -> str:
    """裸 SHA-256 摘要 → 平台统一格式 ``sha256:<hex>``。"""
    return HASH_PREFIX + digest.hex()


def sha256_of_canonical(value: Any) -> str:
    """先 JCS 再 SHA-256，返回 ``sha256:<hex>``。

    这条是全平台的哈希口径：payload_hash / snapshot_hash / obj_hash 都走这里。
    """
    return format_hash(hashlib.sha256(canonicalize_bytes(value)).digest())


def is_valid_hash(s: str) -> bool:
    """校验是否符合平台哈希格式。"""
    return bool(_HASH_RE.match(s))
