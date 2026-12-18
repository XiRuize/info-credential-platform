"""证据包导出 —— 从 Store 构造可离线验证的签名式证据包。

结构（对齐 README C5 DoD 的 Sigstore 风格封装）：

{
  "format": "icp-evidence-package", "version": 1,
  "subject":   { obj_id, obj_type, obj_hash, koujing, confidence, payload },
  "chain_segment": { entries[], leaf_index, tree_size, inclusion_proof[], root },
  "anchor":    { date, tree_size, root, alg, mac },
  "issued_at": ...
}

接收方只拿这一个 JSON，就能离线复算：对象哈希 → 链条完整性 → 包含证明 → 锚点承诺。
"""

from __future__ import annotations

from typing import Any

from 数据存储模块.attestation.chain.merkle import inclusion_proof, mth
from 数据存储模块.attestation.chain.chain import HashChain
from 数据存储模块.attestation.normalize import jcs


def build_evidence_package(store, obj_id: str, version: int | None = None) -> dict[str, Any]:
    """导出某对象版本的证据包。

    前提：该对象的 obj_hash 已作为 payload_hash 上过链（L3 签发后 append_chain）。
    """
    obj = store.get_object(obj_id, version)
    obj_hash = obj["obj_hash"]

    entries = store.chain_entries()
    if not entries:
        raise ValueError("链为空，无法导出证据包")

    leaf_index = None
    for e in entries:
        if e.payload_hash == obj_hash:
            leaf_index = e.seq
            break
    if leaf_index is None:
        raise ValueError(f"对象 {obj_id} 的哈希未上链，无凭证可证")

    leaves = HashChain.leaf_hashes(entries)
    root = "sha256:" + mth(leaves).hex()
    proof = [p.hex() for p in inclusion_proof(leaves, leaf_index)]

    anchor_row = store._conn.execute(
        "SELECT date, tree_size, root, alg, mac FROM anchors ORDER BY date DESC LIMIT 1"
    ).fetchone()
    if anchor_row is None:
        raise ValueError("尚无锚点记录：请先 seal_day 再导出证据包")

    return {
        "format": "icp-evidence-package",
        "version": 1,
        "subject": {
            "obj_id": obj["obj_id"],
            "obj_type": obj["type"],
            "obj_hash": obj_hash,
            "koujing": obj["koujing"],
            "confidence": obj["confidence"],
            "payload": obj["payload"],
        },
        "chain_segment": {
            "entries": [
                {
                    "seq": e.seq,
                    "prev_hash": e.prev_hash,
                    "payload_hash": e.payload_hash,
                    "entry_hash": e.entry_hash,
                }
                for e in entries
            ],
            "leaf_index": leaf_index,
            "tree_size": len(entries),
            "inclusion_proof": proof,
            "root": root,
        },
        "anchor": {
            "date": anchor_row[0],
            "tree_size": anchor_row[1],
            "root": anchor_row[2],
            "alg": anchor_row[3],
            "mac": anchor_row[4],
        },
        "issued_at": store._conn.execute(
            "SELECT created_at FROM objects WHERE obj_id = ? AND version = ?",
            (obj["obj_id"], obj["version"]),
        ).fetchone()[0],
    }
