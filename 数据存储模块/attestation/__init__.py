"""存证内核（数据存储模块下属功能）。

包含历史分支 `feat/c1-jcs-hash` 的 C1–C4 能力：
- normalize：RFC 8785 JCS 规范化、ULID、EventEnvelope 与 JSON Schema
- chain：追加式哈希链、RFC 6962 Merkle 包含证明、本地 HMAC 锚点
- store：Blob / 对象 / 链三分区 SQLite 存储与同事务决策留痕
- credential：SD-JWT 凭证签发/验签 Node 服务（C2，源码在 credential/）

该包与 v4 的 `06_evidence.sqlite3` 并存：
`06_evidence` 负责全量数据仓库的证据台账与审计哈希链；
本包负责面向外部交付的“对象哈希 → 链 → Merkle → 锚点 → 证据包”密码学存证。
"""

from .normalize import (
    CanonicalizationError,
    canonicalize,
    canonicalize_bytes,
    format_hash,
    is_valid_hash,
    is_valid_ulid,
    new_id,
    sha256_of_canonical,
)
from .chain import (
    ChainEntry,
    HashChain,
    LocalHmacAnchor,
    verify_anchor_record,
    verify_chain,
    verify_with_anchor,
)
from .store import Store

__all__ = [
    "CanonicalizationError",
    "canonicalize",
    "canonicalize_bytes",
    "format_hash",
    "is_valid_hash",
    "is_valid_ulid",
    "new_id",
    "sha256_of_canonical",
    "ChainEntry",
    "HashChain",
    "LocalHmacAnchor",
    "verify_anchor_record",
    "verify_chain",
    "verify_with_anchor",
    "Store",
]