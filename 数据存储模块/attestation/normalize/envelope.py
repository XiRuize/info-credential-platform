"""EventEnvelope 构造器 —— 归一层产出统一信封的唯一入口。

四条硬约定（README 第六节）在此强制执行：
1. payload 先 JCS 再哈希（防字段顺序影响）；
2. 时间一律 UTC，ISO 8601，以 ``Z`` 结尾；
3. schema 是唯一真源（本模块产出的实例必须通过 event_envelope.schema.json 校验）；
4. 大对象只传 payload_ref 引用，payload_hash 指向归一后的对象。
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import jsonschema

from . import jcs, ulid

_SCHEMA_PATH = Path(__file__).resolve().parent.parent / "schemas" / "event_envelope.schema.json"

_schema_cache: dict[str, Any] = {}


def load_schema(name: str) -> Any:
    """加载 core/schemas/ 下的 JSON Schema（带缓存）。"""
    if name not in _schema_cache:
        _schema_cache[name] = json.loads((_SCHEMA_PATH.parent / name).read_text(encoding="utf-8"))
    return _schema_cache[name]


def utc_now_iso() -> str:
    """UTC ISO 8601，秒级精度，Z 结尾。"""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def validate_against_schema(instance: Any, schema_name: str) -> None:
    """按 schema 校验实例，失败抛 jsonschema.ValidationError。"""
    jsonschema.validate(instance, load_schema(schema_name))


def build_event_envelope(
    *,
    event_type: str,
    actor_kind: str,
    actor_id: str,
    subject_kind: str,
    subject_id: str,
    payload: dict[str, Any],
    sources: list[dict[str, Any]] | None = None,
    payload_ref: str | None = None,
    occurred_at: str | None = None,
    event_id: str | None = None,
) -> dict[str, Any]:
    """构造并通过 schema 校验的 EventEnvelope。

    payload_hash 由本函数计算（JCS 后 SHA-256），调用方不可自带。
    """
    envelope: dict[str, Any] = {
        "event_id": event_id or ulid.new_id(),
        "type": event_type,
        "occurred_at": occurred_at or utc_now_iso(),
        "actor": {"kind": actor_kind, "id": actor_id},
        "subject": {"kind": subject_kind, "id": subject_id},
        "payload_hash": jcs.sha256_of_canonical(payload),
    }
    if payload_ref is not None:
        envelope["payload_ref"] = payload_ref
    if sources:
        envelope["sources"] = sources
    validate_against_schema(envelope, "event_envelope.schema.json")
    return envelope
