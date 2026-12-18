"""RFC 6962 风格 Merkle 树：MTH（Merkle Tree Hash）与包含证明。

自研说明：设计说明第六节列的是借 `transparency-dev/merkle`（JS 侧）；
Python 侧按 RFC 6962 §2.1/2.1.1 自实现，语义与其兼容：
- 空树  = SHA-256(b"")
- 单叶  = SHA-256(0x00 || leaf)
- n>1   = SHA-256(0x01 || MTH(left) || MTH(right))，k 取小于 n 的最大 2 的幂
"""

from __future__ import annotations

import hashlib
from typing import Sequence

ZERO = b"\x00"
ONE = b"\x01"


def _sha256(data: bytes) -> bytes:
    return hashlib.sha256(data).digest()


def _k_of(n: int) -> int:
    """小于 n 的最大 2 的幂（RFC 6962 §2.1 的 k）。"""
    return 1 << ((n - 1).bit_length() - 1)


def mth(leaves: Sequence[bytes]) -> bytes:
    """Merkle Tree Hash（RFC 6962 §2.1）。leaves 为叶哈希列表。"""
    n = len(leaves)
    if n == 0:
        return _sha256(b"")
    if n == 1:
        return _sha256(ZERO + leaves[0])
    k = _k_of(n)
    return _sha256(ONE + mth(leaves[:k]) + mth(leaves[k:]))


def inclusion_proof(leaves: Sequence[bytes], index: int) -> list[bytes]:
    """生成第 index 个叶的包含证明（RFC 6962 §2.1.1 的 PATH）。

    返回顺序：自底向上（第一个元素是 index 的直接兄弟）。
    """
    n = len(leaves)
    if not 0 <= index < n:
        raise IndexError(f"index {index} 超出范围 [0, {n})")
    if n == 1:
        return []
    k = _k_of(n)
    if index < k:
        return inclusion_proof(leaves[:k], index) + [mth(leaves[k:])]
    return inclusion_proof(leaves[k:], index - k) + [mth(leaves[:k])]


def _expected_path_len(index: int, tree_size: int) -> int:
    if tree_size <= 1:
        return 0
    k = _k_of(tree_size)
    if index < k:
        return 1 + _expected_path_len(index, k)
    return 1 + _expected_path_len(index - k, tree_size - k)


def verify_inclusion(
    leaf_hash: bytes,
    index: int,
    tree_size: int,
    proof: Sequence[bytes],
    root: bytes,
) -> bool:
    """验证叶哈希在 tree_size 棵叶的树中，包含证明收敛到 root（RFC 6962 §2.1.2）。

    proof 与 inclusion_proof 输出顺序一致（自底向上）。
    """
    if not 0 <= index < tree_size:
        return False
    if len(proof) != _expected_path_len(index, tree_size):
        return False

    def calc(i: int, n: int, path: Sequence[bytes]) -> bytes:
        if n == 1:
            # RFC 6962：单叶树的 MTH = H(0x00 || leaf)
            return _sha256(ZERO + leaf_hash)
        k = _k_of(n)
        if i < k:
            left = calc(i, k, path[:-1])
            return _sha256(ONE + left + path[-1])
        right = calc(i - k, n - k, path[:-1])
        return _sha256(ONE + path[-1] + right)

    try:
        return calc(index, tree_size, list(proof)) == root
    except IndexError:
        return False
