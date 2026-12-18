"""attestation.chain —— C3 证据链：追加写哈希链 + Merkle 包含证明 + 每日外部锚点。

DoD（历史存证分支验收口径）：
- 篡改任意一条 → 验真失败；
- 截断链尾 → 锚点比对失败。
"""

from .chain import ChainEntry, HashChain, verify_with_anchor
from .anchors import LocalHmacAnchor, verify_anchor_record

verify_chain = HashChain.verify

__all__ = [
    "ChainEntry",
    "HashChain",
    "verify_chain",
    "verify_with_anchor",
    "LocalHmacAnchor",
    "verify_anchor_record",
]
