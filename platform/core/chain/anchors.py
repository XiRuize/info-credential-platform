"""C3 锚点层 —— 每日 Merkle 根的防截断承诺。

生产口径（README 技术选型）：RFC 3161 时间戳（快）+ OpenTimestamps（难篡改）双锚。
本模块先落 **接口 + 本地 HMAC 演示后端**：
- LocalHmacAnchor 用本地密钥对 (date, tree_size, root) 做 HMAC，防改写根值；
- 它 **不等于** 外部时间戳信任，只用于 S1/S2 阶段跑通语义；
- 接 RFC 3161 / OTS 时换后端实现，verify_anchor_record 的调用方不变。
"""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import datetime, timezone
from typing import Any

ANCHOR_ALG = "hmac-sha256"


def _utc_date() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


class LocalHmacAnchor:
    """演示级锚点后端：HMAC 本地密钥。生产替换为 RFC 3161 + OpenTimestamps。"""

    def __init__(self, key: bytes) -> None:
        self._key = key

    def seal(self, root: str, tree_size: int, date: str | None = None) -> dict[str, Any]:
        record = {
            "date": date or _utc_date(),
            "tree_size": tree_size,
            "root": root,
            "alg": ANCHOR_ALG,
        }
        record["mac"] = self._mac(record)
        return record

    def _mac(self, record: dict[str, Any]) -> str:
        payload = json.dumps(
            {k: record[k] for k in ("date", "tree_size", "root", "alg")},
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),  # 紧凑分隔，跨语言（JS 端 JSON.stringify）逐字节一致
        ).encode("utf-8")
        return hmac.new(self._key, payload, hashlib.sha256).hexdigest()


def verify_anchor_record(record: dict[str, Any], key: bytes) -> bool:
    """校验锚点记录未被改写（MAC 对 + 字段齐全）。"""
    try:
        mac = record.get("mac")
        if not mac:
            return False
        payload = json.dumps(
            {k: record[k] for k in ("date", "tree_size", "root", "alg")},
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
        return hmac.compare_digest(
            mac, hmac.new(key, payload, hashlib.sha256).hexdigest()
        )
    except (KeyError, TypeError):
        return False
