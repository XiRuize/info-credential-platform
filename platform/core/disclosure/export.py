"""角色版证据包导出 —— 基于 C6 全量证据包做角色裁剪 + 字段承诺。

包结构在 C6 基础上增加 disclosure 节：

  "disclosure": {
    "role": "competitor",
    "revealed_commitments": {"payload.title": "sha256:…", …},
    "manifest_mac": "…"   # HMAC({obj_hash, role, commitments})，平台披露密钥
  }

  subject.payload 只含该角色可见字段（阈值未到的字段一并隐藏）。

设计约束：裁剪后复算不出完整 obj_hash，所以字段归属靠"承诺 + manifest_mac"，
隐藏字段零出现（无值亦无承诺）。
"""

from __future__ import annotations

import hashlib
import hmac
import json
from typing import Any

from core.verifier.export import build_evidence_package
from core.normalize import jcs
from core.disclosure.policy import visible_paths, path_get, _MISSING


def field_commitment(value: Any) -> str:
    """字段承诺：sha256(JCS(value))。值本身可为任意 JSON 类型。"""
    return "sha256:" + hashlib.sha256(jcs.canonicalize_bytes(value)).hexdigest()


def manifest_mac(obj_hash: str, role: str, commitments: dict[str, str], key: bytes) -> str:
    payload = json.dumps(
        {"commitments": commitments, "obj_hash": obj_hash, "role": role},
        sort_keys=True, ensure_ascii=False, separators=(",", ":"),
    ).encode("utf-8")
    return hmac.new(key, payload, hashlib.sha256).hexdigest()


def export_role_package(
    store,
    obj_id: str,
    role: str,
    disclosure_key: bytes,
    version: int | None = None,
) -> dict[str, Any]:
    """导出某对象某角色的裁剪版证据包。"""
    base = build_evidence_package(store, obj_id, version)
    subject = base["subject"]

    paths = visible_paths(role, subject)
    trimmed: dict[str, Any] = {"payload": {}}  # 路径相对 subject 根
    commitments: dict[str, str] = {}
    for path in paths:
        value = path_get(subject, path)
        if value is _MISSING:
            continue
        _set_path(trimmed, path, value)
        commitments[path] = field_commitment(value)

    base["subject"]["payload"] = trimmed["payload"]
    base["disclosure"] = {
        "role": role,
        "revealed_commitments": commitments,
        "manifest_mac": manifest_mac(subject["obj_hash"], role, commitments, disclosure_key),
    }
    return base


def _set_path(target: dict[str, Any], path: str, value: Any) -> None:
    parts = path.split(".")
    cur = target
    for part in parts[:-1]:
        cur = cur.setdefault(part, {})
    cur[parts[-1]] = value
