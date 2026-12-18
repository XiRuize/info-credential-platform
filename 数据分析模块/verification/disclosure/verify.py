"""角色版证据包离线验证 —— 复用 C6 链侧检查 + 承诺链检查。

检查项（角色版 9 项）：
  package_format / chain_segment / subject_on_chain / inclusion_proof /
  root_consistency / tree_size_consistency / anchor_commitment   （与 C6 相同语义）
  disclosure_manifest  —— manifest_mac 复算（披露密钥）
  field_commitments    —— 每个被披露字段 sha256(JCS(value)) == 承诺
  no_uncommitted_field —— payload 中不得出现任何未承诺字段（结构性防泄漏）

注意：角色版不检查 subject_hash 全量复算（裁剪后本就复算不出），
obj_hash 的真实性由链上 commitment + manifest_mac 共同背书。
"""

from __future__ import annotations

import json
from typing import Any

from 数据存储模块.attestation.normalize import jcs
from ..verify import (
    _FORMAT, _VERSION, _check, _verify_chain_segment, _verify_anchor,
)
from 数据存储模块.attestation.chain.merkle import verify_inclusion
from .export import field_commitment, manifest_mac


def verify_role_package(pkg: dict[str, Any], anchor_key: bytes, disclosure_key: bytes) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []

    if not _check(
        checks, "package_format",
        pkg.get("format") == _FORMAT and pkg.get("version") == _VERSION
        and isinstance(pkg.get("disclosure"), dict),
        f"format={pkg.get('format')} version={pkg.get('version')}",
    ):
        return {"status": "fail", "checks": checks, "subject": None}

    subject = pkg["subject"]
    seg = pkg["chain_segment"]
    anchor = pkg["anchor"]
    disclosure = pkg["disclosure"]

    # —— 链侧六项（语义同 C6，但主体哈希取链上承诺而非本地复算）——
    entries = seg["entries"]
    chain_ok, why = _verify_chain_segment(entries)
    ok2 = _check(checks, "chain_segment", chain_ok, why)

    ok3 = False
    if ok2 and 0 <= seg["leaf_index"] < len(entries):
        ok3 = _check(
            checks, "subject_on_chain",
            entries[seg["leaf_index"]]["payload_hash"] == subject["obj_hash"],
            f"leaf_index={seg['leaf_index']}",
        )
    else:
        _check(checks, "subject_on_chain", False, "leaf_index 越界或链段已断")

    leaf_hash = bytes.fromhex(entries[seg["leaf_index"]]["entry_hash"].removeprefix("sha256:"))
    proof = [bytes.fromhex(p) for p in seg["inclusion_proof"]]
    ok4 = _check(
        checks, "inclusion_proof",
        verify_inclusion(leaf_hash, seg["leaf_index"], seg["tree_size"], proof,
                         bytes.fromhex(seg["root"].removeprefix("sha256:"))),
        f"tree_size={seg['tree_size']} proof_len={len(proof)}",
    )
    ok5 = _check(checks, "root_consistency", seg["root"] == anchor["root"], "")
    ok6 = _check(
        checks, "tree_size_consistency",
        anchor["tree_size"] == seg["tree_size"] == len(entries),
        f"anchor={anchor['tree_size']} entries={len(entries)}",
    )
    ok7 = _verify_anchor(anchor, anchor_key, checks)

    # —— 承诺链三项 ——
    commitments: dict[str, str] = disclosure.get("revealed_commitments", {})
    ok8 = _check(
        checks, "disclosure_manifest",
        disclosure.get("manifest_mac")
        == manifest_mac(subject["obj_hash"], disclosure.get("role", ""), commitments, disclosure_key),
        f"role={disclosure.get('role')} fields={len(commitments)}",
    )

    fails: list[str] = []
    payload_flat = _flatten(subject.get("payload", {}))
    for path, committed in commitments.items():
        got = payload_flat.get(path)
        if got is None:
            fails.append(f"{path}: 承诺了但字段缺失")
        elif field_commitment(got) != committed:
            fails.append(f"{path}: 值与承诺不符")
    ok9 = _check(
        checks, "field_commitments",
        not fails, "; ".join(fails) or f"{len(commitments)} 项全部一致",
    )

    uncommitted = sorted(set(payload_flat) - set(commitments))
    ok10 = _check(
        checks, "no_uncommitted_field",
        not uncommitted, "、".join(uncommitted) or "payload 与承诺集一一对应",
    )

    status = "pass" if all([ok2, ok3, ok4, ok5, ok6, ok7, ok8, ok9, ok10]) else "fail"
    return {"status": status, "checks": checks, "subject": subject}


def _flatten(payload: dict[str, Any], prefix: str = "payload") -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in payload.items():
        path = f"{prefix}.{k}"
        if isinstance(v, dict):
            out.update(_flatten(v, path))
        else:
            out[path] = v
    return out
