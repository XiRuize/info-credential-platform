"""Python 离线验证器 —— 全量检查，逐条给出 pass/fail 与原因。

只依赖 hashlib/json 与 core.normalize（本地 JCS 实现），零网络调用。
检查顺序：对象哈希 → 链段完整性 → 主体上链 → 包含证明 → 锚点承诺。
"""

from __future__ import annotations

import hashlib
import hmac
import json
from typing import Any

from 数据存储模块.attestation.normalize import jcs
from 数据存储模块.attestation.chain.merkle import verify_inclusion

_FORMAT = "icp-evidence-package"
_VERSION = 1
ANCHOR_ALGS = ("hmac-sha256", "rfc3161+ots")  # 演示后端 + 生产双锚


def _check(checks: list[dict], name: str, ok: bool, detail: str = "") -> bool:
    checks.append({"check": name, "ok": ok, "detail": detail})
    return ok


def verify_evidence_package(pkg: dict[str, Any], anchor_key: bytes) -> dict[str, Any]:
    """验证证据包。返回 {status, checks, subject}，status ∈ {pass, fail}。"""
    checks: list[dict[str, Any]] = []

    if not _check(
        checks, "package_format",
        pkg.get("format") == _FORMAT and pkg.get("version") == _VERSION,
        f"format={pkg.get('format')} version={pkg.get('version')}",
    ):
        return {"status": "fail", "checks": checks, "subject": None}

    subject = pkg["subject"]
    seg = pkg["chain_segment"]
    anchor = pkg["anchor"]

    # 1. 对象哈希复算（JCS 口径与 L2/L4 一致：type+koujing+confidence+payload）
    recomputed = jcs.sha256_of_canonical(
        {
            "type": subject["obj_type"],
            "koujing": subject["koujing"],
            "confidence": subject["confidence"],
            "payload": subject["payload"],
        }
    )
    ok1 = _check(
        checks, "subject_hash",
        recomputed == subject["obj_hash"],
        f"recomputed={recomputed[:19]}… stated={subject['obj_hash'][:19]}…",
    )

    # 2. 链段完整性：seq 连续 + prev 链接 + entry_hash 复算
    entries = seg["entries"]
    chain_ok, why = _verify_chain_segment(entries)
    ok2 = _check(checks, "chain_segment", chain_ok, why)

    # 3. 主体确实上链：leaf_index 处的 payload_hash == subject.obj_hash
    ok3 = False
    if ok2 and 0 <= seg["leaf_index"] < len(entries):
        ok3 = _check(
            checks, "subject_on_chain",
            entries[seg["leaf_index"]]["payload_hash"] == subject["obj_hash"],
            f"leaf_index={seg['leaf_index']}",
        )
    else:
        _check(checks, "subject_on_chain", False, "leaf_index 越界或链段已断")

    # 4. 包含证明收敛到树根（叶 = leaf_index 处条目的 entry_hash，链段校验已复算过它）
    leaf_hash = bytes.fromhex(entries[seg["leaf_index"]]["entry_hash"].removeprefix("sha256:"))
    proof = [bytes.fromhex(p) for p in seg["inclusion_proof"]]
    ok4 = _check(
        checks, "inclusion_proof",
        verify_inclusion(leaf_hash, seg["leaf_index"], seg["tree_size"], proof,
                         bytes.fromhex(seg["root"].removeprefix("sha256:"))),
        f"tree_size={seg['tree_size']} proof_len={len(proof)}",
    )

    # 5. 根一致：链段 root == 锚点 root
    ok5 = _check(
        checks, "root_consistency",
        seg["root"] == anchor["root"],
        f"segment={seg['root'][:19]}… anchored={anchor['root'][:19]}…",
    )

    # 6. 尺寸一致：锚点承诺的叶数 == 树尺寸（截断检测）
    ok6 = _check(
        checks, "tree_size_consistency",
        anchor["tree_size"] == seg["tree_size"] == len(entries),
        f"anchor={anchor['tree_size']} segment={seg['tree_size']} entries={len(entries)}",
    )

    # 7. 锚点承诺校验（演示后端 HMAC；生产换 RFC 3161 + OpenTimestamps，接口不变）
    ok7 = _verify_anchor(anchor, anchor_key, checks)

    status = "pass" if all([ok1, ok2, ok3, ok4, ok5, ok6, ok7]) else "fail"
    return {"status": status, "checks": checks, "subject": subject}


def _verify_chain_segment(entries: list[dict]) -> tuple[bool, str]:
    prev = "genesis"
    for idx, e in enumerate(entries):
        if e["seq"] != idx:
            return False, f"seq 断档于位置 {idx}"
        if e["prev_hash"] != prev:
            return False, f"prev_hash 断链于 seq={e['seq']}"
        recomputed = jcs.sha256_of_canonical(
            {"seq": e["seq"], "prev_hash": e["prev_hash"], "payload_hash": e["payload_hash"]}
        )
        if recomputed != e["entry_hash"]:
            return False, f"entry_hash 复算不符于 seq={e['seq']}"
        prev = e["entry_hash"]
    return True, f"{len(entries)} 条连续"


def _verify_anchor(anchor: dict[str, Any], key: bytes, checks: list[dict]) -> bool:
    if anchor.get("alg") not in ANCHOR_ALGS:
        return _check(checks, "anchor_commitment", False, f"未知锚点算法 {anchor.get('alg')}")
    payload = json.dumps(
        {k: anchor[k] for k in ("date", "tree_size", "root", "alg")},
        sort_keys=True, ensure_ascii=False, separators=(",", ":"),
    ).encode("utf-8")
    expected = hmac.new(key, payload, hashlib.sha256).hexdigest()
    return _check(
        checks, "anchor_commitment",
        hmac.compare_digest(expected, anchor.get("mac", "")),
        f"alg={anchor['alg']} date={anchor['date']}",
    )
