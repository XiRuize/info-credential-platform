"""C3 哈希链 —— 只追加的凭证链与完整性验证。

口径约定（沿用 attestation.normalize）：
- entry_hash = sha256(JCS({seq, prev_hash, payload_hash}))，格式 sha256:<hex>；
- prev_hash 指向前一条的 entry_hash，创世为 "genesis"；
- 链区只追加、不可变：任何改写/截断都会被下面的 verify 抓出来。
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any

from ..normalize import jcs

GENESIS = "genesis"


@dataclass(frozen=True)
class ChainEntry:
    """链上一条凭证条目。entry_hash 由本模块计算，写入方不可自带。"""

    seq: int
    prev_hash: str
    payload_hash: str  # 被链住的凭证/对象哈希（sha256:<hex>）
    entry_hash: str = field(default="")

    def __post_init__(self) -> None:
        if not self.entry_hash:
            object.__setattr__(self, "entry_hash", compute_entry_hash(self.seq, self.prev_hash, self.payload_hash))


def compute_entry_hash(seq: int, prev_hash: str, payload_hash: str) -> str:
    return jcs.sha256_of_canonical({"seq": seq, "prev_hash": prev_hash, "payload_hash": payload_hash})


class HashChain:
    """追加写哈希链。内存实现；C4 落库后语义不变。"""

    def __init__(self) -> None:
        self._entries: list[ChainEntry] = []

    @property
    def entries(self) -> list[ChainEntry]:
        # 返回副本的元组，防外部改写
        return list(self._entries)

    def __len__(self) -> int:
        return len(self._entries)

    def append(self, payload_hash: str) -> ChainEntry:
        seq = len(self._entries)
        prev = self._entries[-1].entry_hash if self._entries else GENESIS
        entry = ChainEntry(seq=seq, prev_hash=prev, payload_hash=payload_hash)
        self._entries.append(entry)
        return entry

    @staticmethod
    def verify(entries: list[ChainEntry] | tuple[ChainEntry, ...]) -> tuple[bool, int | None]:
        """全链完整性验证。

        返回 (ok, break_at_seq)：篡改/断链时 break_at 指向第一条坏条目。
        """
        prev = GENESIS
        for idx, e in enumerate(entries):
            if e.seq != idx:
                return False, idx
            if e.prev_hash != prev:
                return False, idx
            if e.entry_hash != compute_entry_hash(e.seq, e.prev_hash, e.payload_hash):
                return False, idx
            prev = e.entry_hash
        return True, None

    @staticmethod
    def leaf_hashes(entries: list[ChainEntry] | tuple[ChainEntry, ...]) -> list[bytes]:
        """叶 = 每条 entry_hash 的裸 32 字节摘要，用于 Merkle 根。"""
        out = []
        for e in entries:
            h = e.entry_hash.removeprefix("sha256:")
            out.append(bytes.fromhex(h))
        return out


def verify_with_anchor(entries, anchor_record: dict[str, Any]) -> tuple[bool, str | None]:
    """链完整性 + 锚点比对（DoD：截断链尾 → 锚点比对失败）。

    anchor_record 由 anchors 层产出，至少含 {date, tree_size, root}。
    """
    ok, break_at = HashChain.verify(entries)
    if not ok:
        return False, f"chain broken at seq={break_at}"
    from .merkle import mth

    leaves = HashChain.leaf_hashes(entries)
    root = "sha256:" + mth(leaves).hex()
    if len(entries) != anchor_record["tree_size"]:
        return False, (
            f"truncation detected: chain has {len(entries)} entries, "
            f"anchor committed tree_size={anchor_record['tree_size']}"
        )
    if root != anchor_record["root"]:
        return False, f"root mismatch: recomputed {root} != anchored {anchor_record['root']}"
    return True, None
