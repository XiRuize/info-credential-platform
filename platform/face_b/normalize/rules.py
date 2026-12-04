"""归一规则表 —— 源可信度 / 通道修正 / 币种最小单位 / 口径映射 / 置信度评分。

金额一律整数最小单位（分/baisa），缺失单列不补零（README C0 payload 约定）。
"""

from __future__ import annotations

import hashlib
from typing import Any

from core.normalize import jcs

# 源可信度（对应 docs/ 信源清单；官方门户高，聚合源中，默认保守）
SOURCE_TRUST: dict[str, float] = {
    "ADGPG-tender-portal": 0.85,   # 官方采购门户
    "WB-procnotices": 0.75,        # 世行采购通告（聚合）
    "LoginWall-portal": 0.90,      # 浏览器档人工在场 → 高置信度（设计说明第五节）
}
SOURCE_TRUST_DEFAULT = 0.60

# 通道修正：镜像有篡改面 → 降；人工在场 → 升
TIER_MODIFIER: dict[str, float] = {"api": 0.0, "proxy": -0.10, "browser": +0.05}

# 币种最小单位小数位（金额 → 整数最小单位）
MINOR_UNITS: dict[str, int] = {"OMR": 3, "USD": 2, "CNY": 2, "EUR": 2, "SAR": 2}

# 口径映射：原文状态字段 → 口径 kind
STATUS_MAP: dict[str, tuple[str, str]] = {
    "open": ("active", "在招"),
    "在招": ("active", "在招"),
    "closed": ("closed", "已截标"),
    "已截标": ("closed", "已截标"),
    "preview": ("preview", "预告"),
    "预告": ("preview", "预告"),
    "channel_verified": ("channel_verified", "通道核验"),
}

# 置信度分级阈值
GRADE_HIGH, GRADE_MEDIUM = 0.80, 0.55


def confidence_score(
    source_id: str,
    tier: str,
    payload: dict[str, Any],
    source_count: int = 1,
) -> float:
    """置信度评分（0–1）。多源加分按独立源数，封顶 +0.21。"""
    score = SOURCE_TRUST.get(source_id, SOURCE_TRUST_DEFAULT)
    score += TIER_MODIFIER.get(tier, 0.0)
    # 字段完整度：缺标题重罚、缺金额轻罚
    if not payload.get("title"):
        score -= 0.20
    if "amount_minor" not in payload:
        score -= 0.10
    # 多源交叉印证：每多一个独立源 +0.07
    score += min(max(source_count - 1, 0), 3) * 0.07
    return max(0.0, min(score, 1.0))


def confidence_grade(score: float) -> str:
    if score >= GRADE_HIGH:
        return "high"
    if score >= GRADE_MEDIUM:
        return "medium"
    return "low"


def judge_koujing(payload: dict[str, Any]) -> dict[str, str]:
    """口径判定：把「这条能不能用」做成字段。状态缺失 → other + 待人工复核。"""
    status = payload.pop("_status_raw", None)
    if status is None:
        status = payload.get("status")
    if status is None:
        return {"kind": "other", "detail": "状态字段缺失，待人工复核"}
    mapped = STATUS_MAP.get(str(status).strip().lower()) or STATUS_MAP.get(str(status).strip())
    if mapped is None:
        return {"kind": "other", "detail": f"未知状态 {status!r}，待人工复核"}
    return {"kind": mapped[0], "detail": mapped[1]}


def identity_fingerprint(obj_type: str, payload: dict[str, Any]) -> str:
    """业务身份指纹（去重键）：external_id 优先，退化用 title+country。"""
    external_id = payload.get("tender_id") or payload.get("id") or payload.get("external_id")
    if external_id:
        identity = {"external_id": str(external_id)}
    else:
        identity = {"title": payload.get("title"), "country": payload.get("country")}
    return hashlib.sha256(jcs.canonicalize_bytes({"type": obj_type, "identity": identity})).hexdigest()
