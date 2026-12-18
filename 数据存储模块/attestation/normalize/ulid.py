"""ULID 生成 —— 全平台唯一 ID 口径（event_id / raw_id / obj_id / cred_id）。"""

from __future__ import annotations

import re
from typing import Final

import ulid as _ulid  # ulid-py 包（提供 ULID 类；python-ulid 才有 .new()）

__all__ = ["new_id", "is_valid_ulid", "ULID_RE"]

_ULID_RE: Final = re.compile(r"^[0-9A-HJKMNP-TV-Z]{26}$")


def new_id() -> str:
    """生成新 ULID（26 字符，Crockford Base32，大写）。"""
    return str(_ulid.ULID())


def is_valid_ulid(s: str) -> bool:
    return bool(_ULID_RE.match(s))
