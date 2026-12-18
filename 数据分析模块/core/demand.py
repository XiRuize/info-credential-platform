# -*- coding: utf-8 -*-
"""Country-aware cross-border demand scoring (需求大小与方向).

Base direction comes from industry × stage (see ``needs.py``). This module adds
the two things a banker actually argues about:

1. **where** the money moves — currency regime, FX controls, payment terms in
   that market decide whether FX hedging or cash pooling is the binding product;
2. **how much of it is ours** — the entity's estimated exposure is split across
   countries by the share of its signals and disclosed amounts, never evenly.

Every row keeps ``drivers`` (which country rule fired) and ``basis`` (the text a
reviewer can read), plus ``is_estimate=1`` whenever a number is modelled.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import date
from typing import Any

from .config import AS_OF
from .db import insert
from .needs import build_needs, industry_rule, need_index
from .normalize import clean_text, parse_amount_usd, stable_id
from .stage import STAGE_LABEL

# 国别/地区画像：对六条产品线的乘数与一句"为什么"
COUNTRY_PROFILE: dict[str, dict[str, Any]] = {
    "沙特阿拉伯": {"mult": {"guarantee": 1.25, "ma_project": 1.30, "fx": 1.10, "trade_finance": 1.05, "settlement": 1.05, "cash_mgmt": 0.95},
                 "why": "主权业主+本地分包强制比例，投标/履约保函与项目贷是入场券；里亚尔盯住美元，汇率风险主要来自人民币成本端"},
    "阿联酋": {"mult": {"settlement": 1.20, "cash_mgmt": 1.25, "trade_finance": 1.15, "ma_project": 1.10, "fx": 1.05, "guarantee": 1.05},
             "why": "迪拜/阿布扎比是中资区域总部与转口枢纽，多币种账户、区域资金归集与转口贸易融资需求集中"},
    "卡塔尔": {"mult": {"ma_project": 1.25, "guarantee": 1.20, "fx": 1.05, "cash_mgmt": 1.00, "trade_finance": 1.00, "settlement": 1.00},
             "why": "LNG 与世界杯后基建延续，主权基金项目偏好 EPC+融资一体方案"},
    "科威特": {"mult": {"ma_project": 1.20, "guarantee": 1.20, "fx": 1.00, "cash_mgmt": 0.95, "trade_finance": 1.00, "settlement": 1.00},
             "why": "政府招标周期长、预付款比例低，承包商现金流压力大，保函与项目贷并重"},
    "阿曼": {"mult": {"guarantee": 1.15, "ma_project": 1.15, "fx": 1.00, "cash_mgmt": 0.95, "trade_finance": 1.05, "settlement": 1.05},
           "why": "中小体量市场，业主分散，履约保函与设备供货融资为主"},
    "巴林": {"mult": {"settlement": 1.10, "cash_mgmt": 1.10, "guarantee": 1.00, "ma_project": 1.00, "fx": 1.00, "trade_finance": 1.00},
           "why": "海湾金融中心，区域财资与结算通道价值高于项目本身"},
    "埃及": {"mult": {"fx": 1.35, "settlement": 1.25, "trade_finance": 1.20, "ma_project": 1.10, "guarantee": 1.10, "cash_mgmt": 1.15},
           "why": "多轮本币贬值与外汇短缺，套保与多币种结算/结汇通道是刚需"},
    "土耳其": {"mult": {"fx": 1.30, "settlement": 1.20, "cash_mgmt": 1.15, "trade_finance": 1.10, "guarantee": 1.05, "ma_project": 1.00},
             "why": "高通胀与里拉波动，本币敞口必须对冲；跨境资金池用于利润汇出管理"},
    "摩洛哥": {"mult": {"ma_project": 1.15, "trade_finance": 1.10, "guarantee": 1.10, "fx": 1.00, "settlement": 1.00, "cash_mgmt": 0.95},
             "why": "欧洲近岸制造与新能源基地，设备进口与项目融资为主"},
    "印度尼西亚": {"mult": {"ma_project": 1.20, "trade_finance": 1.15, "cash_mgmt": 1.10, "settlement": 1.10, "fx": 1.10, "guarantee": 1.05},
                 "why": "镍/铝/新能源冶炼产业链投资密集，本地化持股要求带来股权+债权混合结构"},
    "越南": {"mult": {"trade_finance": 1.20, "cash_mgmt": 1.15, "settlement": 1.15, "ma_project": 1.10, "fx": 1.05, "guarantee": 0.95},
           "why": "制造业转移承接地，设备与原材料进口融资、跨境资金池需求强"},
    "泰国": {"mult": {"trade_finance": 1.15, "settlement": 1.10, "cash_mgmt": 1.10, "ma_project": 1.05, "fx": 1.05, "guarantee": 0.95},
           "why": "汽车与电子产业链配套，贸易融资与本地结算为主"},
    "马来西亚": {"mult": {"settlement": 1.15, "cash_mgmt": 1.10, "trade_finance": 1.10, "ma_project": 1.05, "fx": 1.00, "guarantee": 0.95},
              "why": "半导体封测与数据中心投资，跨境结算与资金归集"},
    "新加坡": {"mult": {"cash_mgmt": 1.35, "settlement": 1.25, "ma_project": 1.20, "fx": 1.15, "trade_finance": 1.00, "guarantee": 0.80},
            "why": "区域财资中心首选地，资金池、跨境并购与外汇交易集中在新加坡落地"},
    "巴西": {"mult": {"fx": 1.25, "ma_project": 1.15, "trade_finance": 1.10, "settlement": 1.10, "cash_mgmt": 1.05, "guarantee": 1.00},
           "why": "雷亚尔波动与高税率，套保与本地融资并重"},
    "墨西哥": {"mult": {"trade_finance": 1.20, "ma_project": 1.15, "cash_mgmt": 1.10, "settlement": 1.10, "fx": 1.15, "guarantee": 0.95},
             "why": "近岸外包承接，北美供应链配套投资与比索敞口管理"},
    "南非": {"mult": {"ma_project": 1.15, "fx": 1.10, "guarantee": 1.10, "trade_finance": 1.05, "settlement": 1.05, "cash_mgmt": 1.00},
           "why": "矿业与电力项目，兰特波动与主权风险溢价"},
    "尼日利亚": {"mult": {"fx": 1.30, "settlement": 1.25, "ma_project": 1.15, "trade_finance": 1.10, "guarantee": 1.10, "cash_mgmt": 1.10},
              "why": "外汇管制与奈拉贬值，资金汇出与套保是核心痛点"},
    "埃塞俄比亚": {"mult": {"fx": 1.30, "settlement": 1.25, "ma_project": 1.15, "guarantee": 1.10, "trade_finance": 1.05, "cash_mgmt": 1.10},
               "why": "外汇短缺，项目回款与结汇安排决定交易可行性"},
    "肯尼亚": {"mult": {"ma_project": 1.10, "settlement": 1.10, "fx": 1.05, "guarantee": 1.05, "trade_finance": 1.05, "cash_mgmt": 1.00},
             "why": "东非门户，先令波动与政府付款周期"},
    "乌兹别克斯坦": {"mult": {"ma_project": 1.15, "trade_finance": 1.10, "fx": 1.05, "settlement": 1.05, "guarantee": 1.05, "cash_mgmt": 1.00},
               "why": "外汇改革后开放，苏姆敞口与设备进口融资"},
    "哈萨克斯坦": {"mult": {"ma_project": 1.15, "fx": 1.05, "trade_finance": 1.05, "settlement": 1.00, "guarantee": 1.05, "cash_mgmt": 1.00},
               "why": "坚戈浮动与资源类项目，银团与出口信贷为主"},
    "美国": {"mult": {"ma_project": 1.30, "cash_mgmt": 1.20, "fx": 0.85, "settlement": 1.05, "trade_finance": 1.00, "guarantee": 0.80},
           "why": "以并购与本地化产能为主，美元融资与资金归集；贸易项下汇率风险相对低"},
    "匈牙利": {"mult": {"ma_project": 1.25, "trade_finance": 1.10, "cash_mgmt": 1.05, "settlement": 1.05, "fx": 1.10, "guarantee": 0.85},
            "why": "欧盟内电池与整车产能集聚，绿地投资与 euro 融资"},
    "塞尔维亚": {"mult": {"ma_project": 1.20, "trade_finance": 1.05, "settlement": 1.05, "fx": 1.05, "cash_mgmt": 1.00, "guarantee": 0.90},
             "why": "中资制造集群，绿地投资与设备进口"},
    "波兰": {"mult": {"ma_project": 1.20, "cash_mgmt": 1.10, "trade_finance": 1.10, "fx": 1.10, "settlement": 1.05, "guarantee": 0.85},
           "why": "欧盟制造与物流枢纽，兹罗提敞口与欧盟资金配套"},
}

DEFAULT_PROFILE = {"mult": {k: 1.0 for k in ("settlement", "fx", "trade_finance", "cash_mgmt", "ma_project", "guarantee")},
                   "why": "未配置国别画像，按行业与阶段的基准强度计，不叠加国别溢价"}


def _profile(country: str) -> dict[str, Any]:
    return COUNTRY_PROFILE.get(country, DEFAULT_PROFILE)


def _split_amounts(sigs: list[dict[str, Any]]) -> dict[str, float]:
    """Allocate a company's disclosed exposure across countries by evidence weight."""
    weights: dict[str, float] = {}
    for s in sigs:
        cs = [c.strip() for c in (s.get("country") or "").replace("，", "、").replace(",", "、").split("、") if c.strip()]
        amt = s.get("amount_usd_high") or 0
        base = max(1.0, float(amt))
        for c in cs:
            if c in ("多国/待核", "待核", "未知"):
                continue
            weights[c] = weights.get(c, 0.0) + base / len(cs)
    total = sum(weights.values())
    return {k: v / total for k, v in weights.items()} if total else {}


def build(conn: sqlite3.Connection) -> dict[str, Any]:
    entities = [r["entity_id"] for r in conn.execute(
        "SELECT DISTINCT entity_id FROM signals WHERE entity_id IS NOT NULL AND entity_id<>''")]
    written = 0
    countries: dict[str, float] = {}
    lines: dict[str, float] = {}
    covered = 0
    for eid in entities:
        e = conn.execute("SELECT name,industry,stage,stage_label FROM entities WHERE entity_id=?", (eid,)).fetchone()
        if not e:
            continue
        sigs = [dict(r) for r in conn.execute(
            "SELECT title,country,amount_usd_high,amount_text,event_date,action,source_grade FROM signals "
            "WHERE entity_id=? ORDER BY event_date DESC", (eid,))]
        if not sigs:
            continue
        industry = clean_text(e["industry"])
        if not industry:
            for s in sigs:
                low, high, _ = parse_amount_usd(s["title"])
                industry = clean_text(s["title"])[:30]
                break
        # 同一笔金额只计一次：同一项目的进展公告（签约/开工/投产）会反复出现同样的合同额，
# 累加会把一个 27 亿美元的项目放大成 80 亿。
        seen_amounts: set[tuple[str, str]] = set()
        unique_total = 0.0
        for s in sigs:
            amt = s.get("amount_usd_high") or 0
            if not amt:
                continue
            key = ((s.get("amount_text") or ""), (s.get("action") or ""))
            if key[0] and key in seen_amounts:
                continue
            seen_amounts.add(key)
            unique_total += amt
        total_low = unique_total or None
        total_high = total_low
        base = build_needs(industry, e["stage"] or "S0", total_low, total_high,
                           "高" if any(s.get("source_grade") == "L1" for s in sigs) else "中")
        shares = _split_amounts(sigs)
        if not shares:
            continue
        covered += 1
        for n in base:
            code = n["product_line"]
            for country, share in shares.items():
                prof = _profile(country)
                mult = prof["mult"].get(code, 1.0)
                strength = int(max(5, min(100, round(n["strength"] * mult))))
                est_low = n["est_low_usd"] * share if n.get("est_low_usd") else None
                est_high = n["est_high_usd"] * share if n.get("est_high_usd") else None
                band = "high" if strength >= 70 else ("medium" if strength >= 45 else "watch")
                insert(conn, "demand_scores", {
                    "entity_id": eid, "product_line": code, "country": country,
                    "strength": strength, "band": band,
                    "drivers_json": json.dumps({
                        "industry_rule": industry_rule(industry)[0],
                        "stage": e["stage"], "country_multiplier": mult,
                        "country_why": prof["why"], "share_of_entity": round(share, 3),
                    }, ensure_ascii=False),
                    "est_low_usd": est_low, "est_high_usd": est_high,
                    "confidence": n.get("confidence", "低"), "is_estimate": 1,
                    "basis": "%s｜%s｜阶段 %s｜%s" % (n.get("basis", ""), country,
                                                   STAGE_LABEL.get(e["stage"], ""), prof["why"][:60]),
                    "evidence_id": "",
                })
                written += 1
                countries[country] = countries.get(country, 0.0) + (est_high or 0)
                lines[code] = lines.get(code, 0.0) + (est_high or 0)

    top_countries = sorted(countries.items(), key=lambda x: -x[1])[:15]
    return {
        "rows": written, "entities_covered": covered,
        "countries": len(countries),
        "top_countries": [{"country": c, "exposure_high": round(v, 1)} for c, v in top_countries],
        "by_line": [{"product_line": k, "exposure_high": round(v, 1)}
                    for k, v in sorted(lines.items(), key=lambda x: -x[1])],
    }


def country_matrix(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Country × product matrix for the heat map (average strength)."""
    return [dict(r) for r in conn.execute("""
        SELECT country, product_line, COUNT(*) AS entities,
               ROUND(AVG(strength),1) AS avg_strength,
               SUM(CASE WHEN band='high' THEN 1 ELSE 0 END) AS high_count,
               ROUND(SUM(COALESCE(est_high_usd,0)),1) AS exposure_high
        FROM demand_scores GROUP BY country, product_line
        ORDER BY country, product_line""")]