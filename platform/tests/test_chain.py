"""C3 DoD 测试：篡改任意一条→验真失败；截断链尾→锚点比对失败。"""

import hashlib
import os

import pytest

from core.chain import HashChain, ChainEntry, verify_with_anchor, LocalHmacAnchor, verify_anchor_record
from core.chain.merkle import mth, inclusion_proof, verify_inclusion


def _build_chain(n=50):
    chain = HashChain()
    for i in range(n):
        chain.append("sha256:" + hashlib.sha256(f"cred-{i}".encode()).hexdigest())
    return chain


# ---------------------------------------------------------------------------
# 链完整性
# ---------------------------------------------------------------------------

def test_chain_valid_after_append():
    ok, break_at = HashChain.verify(_build_chain().entries)
    assert ok is True and break_at is None


def test_chain_empty():
    ok, break_at = HashChain.verify([])
    assert ok is True


def test_tampered_payload_hash_detected():
    entries = _build_chain().entries
    evil = dict(entries[10].__dict__) if hasattr(entries[10], "__dict__") else None
    # frozen dataclass：用 object.__setattr__ 构造被篡改副本
    import dataclasses

    tampered = [dataclasses.replace(entries[10], payload_hash="sha256:" + "f" * 64) if i == 10 else e
                for i, e in enumerate(entries)]
    ok, break_at = HashChain.verify(tampered)
    assert ok is False and break_at == 10


def test_tampered_with_recomputed_entry_hash_still_caught_by_next_link():
    """攻击者把篡改条目的 entry_hash 也重算——下一条的 prev_hash 断链，照样被抓。"""
    import dataclasses

    entries = _build_chain().entries
    e10 = dataclasses.replace(entries[10], payload_hash="sha256:" + "a" * 64)
    # ChainEntry.__post_init__ 只在 entry_hash 为空时重算，replace 保留了旧值；强制重算：
    object.__setattr__(e10, "entry_hash", "")
    object.__setattr__(e10, "entry_hash", e10.entry_hash or None)  # noop 保护
    e10 = dataclasses.replace(e10, entry_hash="")
    e10 = dataclasses.replace(e10, entry_hash=__import__("core.chain.chain", fromlist=["compute_entry_hash"]).compute_entry_hash(e10.seq, e10.prev_hash, e10.payload_hash))
    tampered = [e10 if i == 10 else e for i, e in enumerate(entries)]
    ok, break_at = HashChain.verify(tampered)
    assert ok is False and break_at == 11  # 断在第 11 条的 prev_hash


def test_seq_gap_detected():
    entries = _build_chain(5).entries
    # 丢掉中间一条（非尾部）：seq 断档
    gapped = [e for i, e in enumerate(entries) if i != 2]
    ok, break_at = HashChain.verify(gapped)
    assert ok is False and break_at == 2


# ---------------------------------------------------------------------------
# Merkle（RFC 6962 语义）
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("n", [1, 2, 3, 4, 5, 7, 8, 13, 16])
def test_merkle_inclusion_all_indices(n):
    leaves = [hashlib.sha256(f"leaf-{i}".encode()).digest() for i in range(n)]
    root = mth(leaves)
    for i in range(n):
        proof = inclusion_proof(leaves, i)
        assert verify_inclusion(leaves[i], i, n, proof, root), f"index {i} 应可验证"


def test_merkle_tampered_leaf_rejected():
    leaves = [hashlib.sha256(f"leaf-{i}".encode()).digest() for i in range(7)]
    root = mth(leaves)
    evil = hashlib.sha256(b"evil").digest()
    proof = inclusion_proof(leaves, 3)
    assert verify_inclusion(evil, 3, 7, proof, root) is False


def test_merkle_wrong_index_rejected():
    leaves = [hashlib.sha256(f"leaf-{i}".encode()).digest() for i in range(7)]
    root = mth(leaves)
    proof = inclusion_proof(leaves, 2)
    assert verify_inclusion(leaves[2], 4, 7, proof, root) is False


def test_merkle_wrong_tree_size_rejected():
    leaves5 = [hashlib.sha256(f"leaf-{i}".encode()).digest() for i in range(5)]
    leaves6 = leaves5 + [hashlib.sha256(b"extra").digest()]
    root6 = mth(leaves6)
    proof = inclusion_proof(leaves6, 5)
    # 用 6 叶树的证明去验 5 叶尺寸 → 拒绝
    assert verify_inclusion(leaves6[5], 5, 5, proof, root6) is False


def test_mth_empty_and_single():
    assert mth([]) == hashlib.sha256(b"").digest()
    leaf = hashlib.sha256(b"x").digest()
    assert mth([leaf]) == hashlib.sha256(b"\x00" + leaf).digest()


# ---------------------------------------------------------------------------
# 锚点与截断检测（DoD 第二条）
# ---------------------------------------------------------------------------

ANCHOR_KEY = b"local-demo-anchor-key"


def test_anchor_seal_and_verify_ok():
    anchor = LocalHmacAnchor(ANCHOR_KEY)
    record = anchor.seal(root="sha256:" + "11" * 32, tree_size=42, date="2026-12-04")
    assert verify_anchor_record(record, ANCHOR_KEY) is True


def test_anchor_tampered_root_rejected():
    anchor = LocalHmacAnchor(ANCHOR_KEY)
    record = anchor.seal(root="sha256:" + "11" * 32, tree_size=42)
    record["root"] = "sha256:" + "ee" * 32
    assert verify_anchor_record(record, ANCHOR_KEY) is False


def test_anchor_wrong_key_rejected():
    anchor = LocalHmacAnchor(ANCHOR_KEY)
    record = anchor.seal(root="sha256:" + "11" * 32, tree_size=42)
    assert verify_anchor_record(record, b"other-key") is False


def test_full_verify_ok_with_anchor():
    chain = _build_chain(30)
    entries = chain.entries
    leaves = HashChain.leaf_hashes(entries)
    root = "sha256:" + mth(leaves).hex()
    anchor = LocalHmacAnchor(ANCHOR_KEY)
    record = anchor.seal(root=root, tree_size=len(entries))
    ok, reason = verify_with_anchor(entries, record)
    assert ok is True and reason is None


def test_truncated_tail_detected_by_anchor():
    """DoD：截断链尾 → 锚点比对失败。"""
    chain = _build_chain(30)
    entries = chain.entries
    leaves = HashChain.leaf_hashes(entries)
    anchor = LocalHmacAnchor(ANCHOR_KEY)
    record = anchor.seal(root="sha256:" + mth(leaves).hex(), tree_size=30)
    truncated = entries[:25]  # 攻击者抹掉最后 5 条
    ok, reason = verify_with_anchor(truncated, record)
    assert ok is False
    assert "truncation" in reason


def test_tampered_entry_detected_by_chain_check():
    chain = _build_chain(30)
    import dataclasses

    entries = list(chain.entries)
    entries[7] = dataclasses.replace(entries[7], payload_hash="sha256:" + "c" * 64)
    leaves = HashChain.leaf_hashes(chain.entries)
    anchor = LocalHmacAnchor(ANCHOR_KEY)
    record = anchor.seal(root="sha256:" + mth(leaves).hex(), tree_size=30)
    ok, reason = verify_with_anchor(entries, record)
    assert ok is False and "chain broken" in reason
