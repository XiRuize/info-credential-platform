"""实体解析规则表 —— 名称规范化 / 相似度 / 合并策略 / 实体置信度。

合并策略 fail-closed（设计说明 B3）：
- 自动合并的唯一条件是规范化后逐字节相同（消除大小写、标点、空白、法定后缀后的形态）；
- 相似度落在灰带（REVIEW_BAND_MIN ≤ score < 1.0）→ 不自动合并、也不丢弃，进人工复核队列；
- 相似度低于灰带 → 视为不同实体直接新建（错新建可人工纠偏，错合并会污染整条证据链）。

「错新建可逆、错合并难逆」是不对称风险，宁可两立待复核。
"""

from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher
from typing import Any

from face_b.normalize.rules import GRADE_HIGH, GRADE_MEDIUM, SOURCE_TRUST, SOURCE_TRUST_DEFAULT

# 法定后缀（规范化时剥除；顺序无关，循环剥到剥不动）
LEGAL_SUFFIXES_EN = [
    "co ltd", "co. ltd", "co ltd.", "company limited", "co limited",
    "limited", "ltd", "llc", "llp", "inc", "incorporated", "corp",
    "corporation", "company", "co", "plc", "gmbh", "s a", "sa de cv",
    "pte ltd", "pte", "joint stock company", "jsc", "ojsc", "kg", "ag",
]
LEGAL_SUFFIXES_CN = [
    "股份有限公司", "有限责任公司", "有限公司", "集团公司", "集团",
    "股份公司", "公司",
]
# 别名指示词（剥除前后缀后再剥引导词）
_LEADING = ["the "]

# 灰带下限：≥ 此分进人工复核（<1.0，==1.0 由「规范化后相等」先接管）
REVIEW_BAND_MIN = 0.80

_PUNCT = re.compile(r"[^\w\s]", re.UNICODE)
_WS = re.compile(r"\s+")


def normalize_name(name: str) -> str:
    """实体名称规范化：NFKC → casefold → 剥标点 → 压空白 → 剥引导词 → 循环剥法定后缀。

    返回空串视为不可解析（调用方按隔离处理）。
    """
    s = unicodedata.normalize("NFKC", str(name)).casefold().strip()
    s = _PUNCT.sub(" ", s)
    s = _WS.sub(" ", s).strip()
    for lead in _LEADING:
        if s.startswith(lead):
            s = s[len(lead):].strip()
    changed = True
    while changed and s:
        changed = False
        for suf in LEGAL_SUFFIXES_CN:
            if s.endswith(suf) and len(s) > len(suf):
                s = s[: -len(suf)].strip()
                changed = True
        for suf in LEGAL_SUFFIXES_EN:
            if s.endswith(" " + suf) and len(s) > len(suf) + 1:
                s = s[: -(len(suf) + 1)].strip()
                changed = True
    return s


def similarity(a_norm: str, b_norm: str) -> float:
    """规范化形态上的相似度（SequenceMatcher ratio，0–1）。"""
    if not a_norm or not b_norm:
        return 0.0
    return SequenceMatcher(None, a_norm, b_norm).ratio()


def merge_decision(new_norm: str, alias_index: dict[str, str]) -> tuple[str, str, float]:
    """合并判定：返回 (kind, best_entity_id, best_score)。

    kind ∈ exact / review / distinct：
      exact    规范化后与某已知别名逐字节相同 → 自动合并（best_entity_id 即命中实体）；
      review   与某已知别名最佳相似度落在灰带 → 人工复核，不自动动（best 为候选实体）；
      distinct 全部低于灰带 → 新建实体（best_entity_id 为空串）。
    alias_index: {别名规范化形态: entity_id}。
    """
    hit = alias_index.get(new_norm)
    if hit is not None:
        return "exact", hit, 1.0
    best_id, best_score = "", 0.0
    for norm, eid in alias_index.items():
        sc = similarity(new_norm, norm)
        if sc > best_score:
            best_id, best_score = eid, sc
    if best_score >= REVIEW_BAND_MIN:
        return "review", best_id, best_score
    return "distinct", "", best_score


def entity_confidence(evidence: list[dict[str, Any]]) -> str:
    """实体置信度：取全部证据源的最高可信度打底 + 独立源数加分（封顶 +0.21）。

    evidence: [{source_id, ...}]（实体出处，去重后）。
    """
    if not evidence:
        return "low"
    score = max(SOURCE_TRUST.get(e["source_id"], SOURCE_TRUST_DEFAULT) for e in evidence)
    n_sources = len({e["source_id"] for e in evidence})
    score += min(max(n_sources - 1, 0), 3) * 0.07
    if score >= GRADE_HIGH:
        return "high"
    if score >= GRADE_MEDIUM:
        return "medium"
    return "low"


# 实体解析消费的提及角色（与 B2 归一透传字段一一对应）
MENTION_ROLES = ("buyer", "winner", "supplier", "contractor")
