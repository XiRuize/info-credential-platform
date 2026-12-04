"""B2 归一与口径 —— Raw + 原始字节 → CanonicalObject（C0 schema）。

设计说明第五节的 L2 职责：解析、去重、实体对齐（B3 做）、口径判定、置信度；
解析不了 → 进隔离区，原文保留，不丢。

三个核心机制：
- 去重指纹：业务身份（external_id 或 title+country）的 JCS 哈希，同身份同对象；
- 多源合并：不同源抓到同一身份 → 升版本 + 合并出处 + 交叉印证加分，每版本各上链；
- 置信度评分：源可信度 × 通道修正 × 字段完整度 × 多源加分 → high/medium/low。
"""

from face_b.normalize.rules import (
    SOURCE_TRUST, TIER_MODIFIER, MINOR_UNITS, STATUS_MAP,
    confidence_score, confidence_grade, judge_koujing, identity_fingerprint,
)
from face_b.normalize.normalizer import NormalizeService

__all__ = [
    "SOURCE_TRUST", "TIER_MODIFIER", "MINOR_UNITS", "STATUS_MAP",
    "confidence_score", "confidence_grade", "judge_koujing", "identity_fingerprint",
    "NormalizeService",
]
