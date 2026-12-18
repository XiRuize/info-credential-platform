# -*- coding: utf-8 -*-
"""Cross-border banking need mapping.

Two layers are kept separate:
1) direction / strength: which product lines are structurally relevant;
2) size: an exposure range as a percentage of disclosed contract value.

Strengths are 0-100. Exposures are estimates in USD million and always carry
is_estimate=1 plus a basis string. Undisclosed contract values stay NULL.
"""
from __future__ import annotations

import math
from typing import Any, Iterable

from .config import PRODUCT_LINES
from .normalize import clean_text, parse_number
from .stage import STAGE_SCORE

LINE_META = {code: {"name": name, "category": category, "description": desc, "sort_order": i}
             for i, (code, name, category, desc) in enumerate(PRODUCT_LINES)}
LINE_ORDER = [code for code, *_ in PRODUCT_LINES]

EXPOSURE = {
    "guarantee": (0.08, 0.15, "投标/履约/预付款保函，EPC 与大型设备出口的前置条件；按合同额 8–15% 估"),
    "ma_project": (0.30, 0.55, "项目贷/银团/出口信贷/跨境并购，按合同额或交易额 30–55% 估"),
    "trade_finance": (0.15, 0.30, "设备与材料采购、信用证/福费廷/买方信贷；按合同额 15–30% 估"),
    "settlement": (1.00, 1.00, "全周期跨境结算流量，按合同额 100% 计（流量口径，非余额）"),
    "fx": (0.50, 0.80, "美元计价、人民币/第三国货币成本，按合同额 50–80% 折算覆盖"),
    "cash_mgmt": (0.00, 0.00, "多国账户与资金归集，按项目数与国家数定性，不折金额"),
}

INDUSTRY_RULES: list[tuple[str, str, list[str], dict[str, int]]] = [
    ("engineering", "工程承包/基建", ["工程", "建筑", "建设", "EPC", "基础设施", "轨道", "隧道", "市政", "港航", "水利", "洁净室", "安装"],
     {"ma_project": 5, "guarantee": 5, "trade_finance": 4, "fx": 4, "settlement": 5, "cash_mgmt": 3}),
    ("auto", "汽车/零部件制造", ["汽车", "整车", "商用车", "零部件", "轮胎", "橡胶", "密封件", "内饰"],
     {"ma_project": 4, "guarantee": 2, "trade_finance": 4, "fx": 4, "settlement": 4, "cash_mgmt": 3}),
    ("resources", "资源/矿业/油气", ["矿业", "铜矿", "矿山", "资源", "油气", "石化", "石油", "海洋工程", "化工", "有色"],
     {"ma_project": 5, "guarantee": 3, "trade_finance": 4, "fx": 4, "settlement": 4, "cash_mgmt": 3}),
    ("healthcare", "医药/医疗", ["医药", "医疗", "生物", "创新药", "CXO", "制药"],
     {"ma_project": 2, "guarantee": 1, "trade_finance": 3, "fx": 3, "settlement": 4, "cash_mgmt": 2}),
    ("consumer", "消费/建材/贸易", ["消费", "零售", "贸易", "食品", "饮料", "陶瓷", "建材", "家居"],
     {"ma_project": 3, "guarantee": 2, "trade_finance": 4, "fx": 4, "settlement": 5, "cash_mgmt": 3}),
    ("tech", "科技/半导体/电子", ["半导体", "电子", "PCB", "印制电路", "数据", "通信", "芯片", "碳化硅", "软件"],
     {"ma_project": 3, "guarantee": 2, "trade_finance": 4, "fx": 4, "settlement": 4, "cash_mgmt": 3}),
    ("logistics", "物流/航运/港口/装备", ["物流", "航运", "港口", "船舶", "重工", "机械", "激光", "光电", "装备", "精密"],
     {"ma_project": 4, "guarantee": 3, "trade_finance": 4, "fx": 4, "settlement": 4, "cash_mgmt": 3}),
    ("equipment", "电力设备/储能/新能源", ["设备", "储能", "光伏", "风电", "电池", "锂电", "新能源", "输配电", "智能电表", "电力设备", "电气", "制冷", "压缩机", "智能"],
     {"ma_project": 3, "guarantee": 3, "trade_finance": 4, "fx": 4, "settlement": 4, "cash_mgmt": 3}),
    ("manufacturing", "先进制造/新材料", ["制造", "包装", "铝加工", "新材料", "玻璃"],
     {"ma_project": 3, "guarantee": 3, "trade_finance": 4, "fx": 4, "settlement": 4, "cash_mgmt": 3}),
]


def industry_rule(industry: str) -> tuple[str, str, dict[str, int]]:
    text = clean_text(industry)
    for code, label, keywords, strengths in INDUSTRY_RULES:
        if any(k.lower() in text.lower() for k in keywords):
            return code, label, strengths
    # fall back to a small positive mapping rather than a false precision
    return "general", "综合/待细分", {
        "ma_project": 3, "guarantee": 2, "trade_finance": 3,
        "fx": 3, "settlement": 3, "cash_mgmt": 2,
    }


STAGE_ADJUST = {
    "S0": {"ma_project": 5, "cash_mgmt": 5, "trade_finance": -5, "guarantee": -10},
    "S1": {"ma_project": 10, "guarantee": 5, "settlement": 5},
    "S2": {"trade_finance": 10, "settlement": 10, "fx": 5, "guarantee": 10},
    "S3": {"ma_project": 10, "guarantee": 10, "trade_finance": 5},
    "S4": {"cash_mgmt": 10, "settlement": 5, "fx": 5, "ma_project": -5},
    "S5": {"ma_project": 10, "cash_mgmt": 5, "settlement": 5, "ma_project2": 5},
}


def _clamp(v: float, lo: float = 10, hi: float = 100) -> int:
    return int(max(lo, min(hi, round(v))))


def build_needs(
    industry: str,
    stage: str,
    amount_low_usd_m: float | None,
    amount_high_usd_m: float | None,
    confidence: str = "",
) -> list[dict[str, Any]]:
    rule_code, rule_label, base = industry_rule(industry)
    out = []
    for code in LINE_ORDER:
        score = float(base.get(code, 2) * 20)
        score += STAGE_ADJUST.get(stage, {}).get(code, 0)
        if code == "ma_project":
            score += STAGE_ADJUST.get(stage, {}).get("ma_project2", 0)
        score = _clamp(score)
        factor_low, factor_high, factor_basis = EXPOSURE[code]
        est_low = est_high = None
        if amount_low_usd_m is not None and amount_high_usd_m is not None and factor_high > 0:
            est_low = round(amount_low_usd_m * factor_low, 3)
            est_high = round(amount_high_usd_m * factor_high, 3)
        if code == "cash_mgmt":
            basis = f"{rule_label}；{factor_basis}；按项目/国家数定性，不折金额"
        else:
            basis = f"{rule_label}；{factor_basis}；当前阶段 {stage}".strip("；")
        out.append({
            "product_line": code,
            "label": LINE_META[code]["name"],
            "strength": score,
            "est_low_usd": est_low,
            "est_high_usd": est_high,
            "basis": basis,
            "is_estimate": 1,
            "confidence": "中" if (amount_low_usd_m is not None and code not in ("cash_mgmt",)) else "低",
            "rule": rule_code,
        })
    return out


def normalize_existing_needs(needs: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Normalize the v0 product's relative strengths to 0-100."""
    out = []
    for n in needs:
        code = clean_text(n.get("line"))
        if code not in LINE_META:
            continue
        old = parse_number(n.get("strength")) or 0
        strength = _clamp(old / 18.0 * 100.0, lo=0, hi=100)
        # v0 product stores exposure in 亿美元; the warehouse convention is
        # USD million. Convert once here so every consumer uses one unit.
        low = parse_number(n.get("est_low_usd"))
        high = parse_number(n.get("est_high_usd"))
        out.append({
            "product_line": code,
            "label": LINE_META[code]["name"],
            "strength": strength,
            "est_low_usd": None if low is None else round(low * 100.0, 3),
            "est_high_usd": None if high is None else round(high * 100.0, 3),
            "basis": clean_text(n.get("basis")),
            "is_estimate": 1,
            "confidence": "中",
            "rule": "legacy",
        })
    # Ensure all six lines exist for a consistent product matrix.
    present = {n["product_line"] for n in out}
    for code in LINE_ORDER:
        if code not in present:
            out.append({
                "product_line": code,
                "label": LINE_META[code]["name"],
                "strength": 0,
                "est_low_usd": None,
                "est_high_usd": None,
                "basis": "v0 台账未覆盖该产品线",
                "is_estimate": 1,
                "confidence": "低",
                "rule": "legacy_missing",
            })
    out.sort(key=lambda n: LINE_ORDER.index(n["product_line"]))
    return out


def need_index(needs: Iterable[dict[str, Any]]) -> float:
    scores = sorted((float(n.get("strength") or 0) for n in needs), reverse=True)
    top = scores[:3]
    return round(sum(top) / len(top), 1) if top else 0.0


def amount_score(amount_high_usd_m: float | None) -> float:
    if not amount_high_usd_m or amount_high_usd_m <= 0:
        return 0.0
    return max(0.0, min(100.0, math.log10(amount_high_usd_m + 1) / math.log10(10000.0) * 100.0))


def entity_heat(
    needs: Iterable[dict[str, Any]],
    stage: str,
    amount_high_usd_m: float | None,
    confidence: str,
) -> float:
    from .normalize import confidence_score

    value = (
        0.40 * need_index(needs)
        + 0.30 * STAGE_SCORE.get(stage, 0)
        + 0.15 * amount_score(amount_high_usd_m)
        + 0.15 * confidence_score(confidence)
    )
    return round(value, 1)
