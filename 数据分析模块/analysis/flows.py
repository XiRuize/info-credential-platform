# -*- coding: utf-8 -*-
"""全球供应链「三流」分析层（契约 compass.v4.flows/1）：物流 / 资金流 / 信息流。

只读 v4 库（已 attach master/odi/patent/signal/intel/evidence/market/chain 别名）；
物流部分复用 analysis.shipping。所有业务数字实时计算，缺失值返回 None（null）。
"""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from . import shipping

CST = timezone(timedelta(hours=8))

# 契约约定的主要货币顺序（库中缺项返回 null，不编造）
MAJOR_CURRENCIES = ["美元", "欧元", "日元", "港元", "英镑", "澳元", "新加坡元", "韩元", "泰铢", "迪拉姆", "里亚尔"]

SHIBOR_TENOR_ORDER = ["ON", "1W", "2W", "1M", "3M", "6M", "9M", "1Y"]
LPR_TENOR_ORDER = ["1Y", "5Y"]


def _now_iso() -> str:
    return datetime.now(CST).isoformat(timespec="seconds")


def _num(v: Any) -> float | None:
    if v is None or v == "":
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if f != f else f


def _rows(con, sql: str, params=()) -> list[dict[str, Any]]:
    return [dict(r) for r in con.execute(sql, params).fetchall()]


# ---------------------------------------------------------------- 物流
def _build_logistics(con) -> dict[str, Any]:
    summary_pkg = shipping.shipping_summary(con)
    freight = summary_pkg.get("freight", {})
    by_type = freight.get("by_type", {})
    ccfi = by_type.get("CCFI") or {}
    scfi = by_type.get("SCFI") or {}

    ship_map = shipping.build_shipping_map(con)

    chk = []
    for c in ship_map.get("chokepoints", []):
        chk.append({
            "id": c.get("id"),
            "name": c.get("name"),
            "country": c.get("country"),
            "date": c.get("date"),
            "total": c.get("total"),
            "container": (c.get("types") or {}).get("container"),
            "change_pct": c.get("change_pct"),
            "zscore": c.get("zscore"),
        })
    chk.sort(key=lambda x: abs(x["change_pct"] or 0), reverse=True)

    routes = [
        {"route": r.get("route"), "value": _num(r.get("value")),
         "change": _num(r.get("change")), "period": r.get("period")}
        for r in freight.get("routes", [])
    ]

    lpi = summary_pkg.get("lpi", [])
    lpi_top = [{"country": r.get("country"), "score": _num(r.get("score"))} for r in lpi[:8]]
    lpi_cn = None
    lpi_all = _rows(
        con, "SELECT country, score FROM chain.lpi_score WHERE indicator_code='LP.LPI.OVRL.XQ' "
             "ORDER BY score DESC")
    for i, r in enumerate(lpi_all):
        if r.get("country") == "China":
            lpi_cn = {"country": "China", "score": _num(r.get("score")), "rank": i + 1}
            break

    ports_top = [
        {"id": p.get("id"), "name": p.get("name"), "country": p.get("country"), "total": p.get("total")}
        for p in ship_map.get("top_ports", {}).get("total", [])[:10]
    ]

    return {
        "summary": {
            "ports_total": summary_pkg["summary"].get("ports_total"),
            "countries_total": summary_pkg["summary"].get("countries_total"),
            "chokepoints_total": summary_pkg["summary"].get("chokepoints_total"),
            "port_calls_total": summary_pkg["summary"].get("port_calls_total"),
            "chokepoint_latest_total": summary_pkg["summary"].get("chokepoint_latest_total"),
            "ccfi": _num(ccfi.get("value")),
            "ccfi_change": _num(ccfi.get("change")),
            "scfi": _num(scfi.get("value")),
            "scfi_change": _num(scfi.get("change")),
            "freight_period": ccfi.get("period") or scfi.get("period"),
        },
        "chokepoints": chk,
        "freight_routes": routes,
        "lpi_top": lpi_top,
        "lpi_cn": lpi_cn,
        "ports_top": ports_top,
    }


# ---------------------------------------------------------------- 资金流
def _safe_region_flow(con, dataset_id: str, period: str | None) -> dict[str, list[dict[str, Any]]]:
    """按地区聚合跨境收支 / 结售汇。section 为收支或结售汇三类口径。"""
    sql = ("SELECT region, section, item, value FROM market.region_flow_month "
           "WHERE dataset_id = ?")
    params: list[Any] = [dataset_id]
    if period:
        sql += " AND period = ?"
        params.append(period)
    rows = _rows(con, sql, tuple(params))

    regions: dict[str, dict[str, Any]] = defaultdict(lambda: defaultdict(float))
    items: dict[str, dict[str, Any]] = defaultdict(lambda: defaultdict(float))
    for r in rows:
        val = _num(r.get("value")) or 0.0
        section = r.get("section") or ""
        region = r.get("region") or ""
        item = r.get("item") or ""
        regions[region][section] += val
        items[item][section] += val
    return {"regions": regions, "items": items}


def _crossborder(con) -> dict[str, Any]:
    month_periods = [r["period"] for r in _rows(
        con, "SELECT DISTINCT period FROM market.region_flow_month "
             "WHERE dataset_id='ds_safe_crossborder_region' AND period NOT LIKE '%CUM' ORDER BY period DESC")]
    latest = month_periods[0] if month_periods else None

    # 最新期：地区 + 项目
    agg = _safe_region_flow(con, "ds_safe_crossborder_region", latest)
    region_rows = []
    for region, sec in agg["regions"].items():
        income, exp, bal = sec.get("收入"), sec.get("支出"), sec.get("收支差额")
        region_rows.append({
            "region": region,
            "income": round(income, 4),
            "expenditure": round(exp, 4),
            "balance": round(bal, 4),
            "income_yoy_pct": None,  # 月度同比需去年同期同口径，库内未提供，不编造
        })
    region_rows.sort(key=lambda x: -(x["income"] + x["expenditure"]))

    item_rows = []
    for item, sec in agg["items"].items():
        item_rows.append({
            "item": item,
            "income": round(sec.get("收入", 0.0), 4),
            "expenditure": round(sec.get("支出", 0.0), 4),
            "balance": round(sec.get("收支差额", 0.0), 4),
        })

    # 全国合计月度序列（跨地区求和）
    series_rows = _rows(
        con, "SELECT period, section, SUM(value) v FROM market.region_flow_month "
             "WHERE dataset_id='ds_safe_crossborder_region' AND period NOT LIKE '%CUM' "
             "GROUP BY period, section ORDER BY period ASC")
    series_map: dict[str, dict[str, float]] = defaultdict(dict)
    for r in series_rows:
        series_map[r["period"]][r["section"]] = _num(r.get("v")) or 0.0
    series = [
        {"ym": ym, "income": round(s.get("收入", 0.0), 4),
         "expenditure": round(s.get("支出", 0.0), 4), "balance": round(s.get("收支差额", 0.0), 4)}
        for ym, s in sorted(series_map.items())
    ]

    return {"period": latest, "unit": "亿美元", "regions": region_rows, "items": item_rows, "series": series}


def _fx_settlement(con) -> dict[str, Any]:
    cum = [r["period"] for r in _rows(
        con, "SELECT DISTINCT period FROM market.region_flow_month "
             "WHERE dataset_id='ds_safe_fx_settlement_region' AND period LIKE '%CUM' ORDER BY period DESC")]
    period = cum[0] if cum else None
    agg = _safe_region_flow(con, "ds_safe_fx_settlement_region", period)

    region_rows = []
    for region, sec in agg["regions"].items():
        settle, sell, bal = sec.get("结汇"), sec.get("售汇"), sec.get("差额")
        region_rows.append({
            "region": region,
            "settle": round(settle, 4),
            "sell": round(sell, 4),
            "balance": round(bal, 4),
        })
    region_rows.sort(key=lambda x: -(x["settle"] + x["sell"]))

    item_rows = []
    for item, sec in agg["items"].items():
        item_rows.append({
            "item": item,
            "settle": round(sec.get("结汇", 0.0), 4),
            "sell": round(sec.get("售汇", 0.0), 4),
            "balance": round(sec.get("差额", 0.0), 4),
        })

    return {"period": period, "unit": "亿美元", "regions": region_rows, "items": item_rows}


def _fx(con) -> dict[str, Any]:
    latest_rows = _rows(con, "SELECT currency, date, cny_per_unit FROM fx_parity_latest")
    latest = {r["currency"]: r for r in latest_rows}
    latest_date = next((r["date"] for r in latest_rows), None)

    majors = []
    for cur in MAJOR_CURRENCIES:
        row = latest.get(cur)
        if row is None:
            majors.append({"currency": cur, "cny_per_unit": None, "change_1y_pct": None})
            continue
        prior = con.execute(
            "SELECT cny_per_unit FROM chain.fx_parity WHERE currency = ? AND date <= ? "
            "ORDER BY date DESC LIMIT 1",
            (cur, (datetime.strptime(row["date"], "%Y-%m-%d") - timedelta(days=365)).strftime("%Y-%m-%d")),
        ).fetchone()
        prior_val = _num(prior["cny_per_unit"]) if prior else None
        change = None
        if prior_val and prior_val != 0:
            change = round((_num(row["cny_per_unit"]) - prior_val) / prior_val * 100, 2)
        majors.append({"currency": cur, "cny_per_unit": _num(row["cny_per_unit"]), "change_1y_pct": change})

    return {"date": latest_date, "majors": majors}


def _rates(con) -> dict[str, Any]:
    shibor_rows = _rows(con, "SELECT tenor, date, rate_pct FROM funding_rate_latest WHERE series='SHIBOR'")
    shibor_map = {r["tenor"]: r for r in shibor_rows}
    shibor = [
        {"tenor": t, "rate_pct": _num(shibor_map[t]["rate_pct"]), "date": shibor_map[t]["date"]}
        for t in SHIBOR_TENOR_ORDER if t in shibor_map
    ]

    lpr_rows = _rows(con, "SELECT tenor, date, rate_pct FROM funding_rate_latest WHERE series='LPR'")
    lpr_map = {r["tenor"]: r for r in lpr_rows}
    lpr = [
        {"tenor": t, "rate_pct": _num(lpr_map[t]["rate_pct"]), "date": lpr_map[t]["date"]}
        for t in LPR_TENOR_ORDER if t in lpr_map
    ]

    sofr_row = con.execute("SELECT date, rate_pct FROM usd_rate_latest WHERE series='SOFR' ORDER BY date DESC LIMIT 1").fetchone()
    sofr = {"date": sofr_row["date"], "rate_pct": _num(sofr_row["rate_pct"])} if sofr_row else None

    shibor_3m = shibor_map.get("3M")
    spread = None
    if shibor_3m and sofr:
        spread = round((_num(shibor_3m["rate_pct"]) or 0) - (sofr["rate_pct"] or 0), 2)

    return {
        "shibor": shibor,
        "lpr": lpr,
        "sofr": sofr,
        "cn_us_spread_3m_pct": spread,
        "spread_note": "3M SHIBOR − SOFR（百分点）",
    }


def _odi(con) -> dict[str, Any]:
    rows = _rows(
        con, "SELECT host_country, COUNT(*) events, SUM(amount_usd_low) lo, SUM(amount_usd_high) hi "
             "FROM odi.odi_event GROUP BY host_country")
    disclosed = [r for r in rows if r["host_country"] not in ("未披露", None, "")]
    undisclosed = next((r for r in rows if r["host_country"] == "未披露"), None)
    disclosed.sort(key=lambda r: -(r["events"] or 0))

    by_country = [
        {"country": r["host_country"], "events": r["events"],
         "amount_usd_low": _num(r["lo"]), "amount_usd_high": _num(r["hi"])}
        for r in disclosed[:12]
    ]
    total = con.execute("SELECT COUNT(*) e, SUM(amount_usd_low) lo, SUM(amount_usd_high) hi FROM odi.odi_event").fetchone()
    return {
        "by_country": by_country,
        "undisclosed": {"events": undisclosed["events"] if undisclosed else 0},
        "total_events": total["e"],
        "total_amount_usd_low": _num(total["lo"]),
        "total_amount_usd_high": _num(total["hi"]),
    }


def _capital(con) -> dict[str, Any]:
    return {
        "crossborder": _crossborder(con),
        "fx_settlement": _fx_settlement(con),
        "fx": _fx(con),
        "rates": _rates(con),
        "odi": _odi(con),
    }


# ---------------------------------------------------------------- 信息流
def _info(con) -> dict[str, Any]:
    # 月度事件序列
    monthly = _rows(
        con, "SELECT SUBSTR(event_date,1,7) ym, COUNT(*) c FROM outbound_timeline "
             "WHERE event_date IS NOT NULL GROUP BY ym ORDER BY ym ASC")
    timeline_monthly = [{"ym": r["ym"], "n": r["c"]} for r in monthly]

    mix = _rows(
        con, "SELECT event_type, event_subtype, COUNT(*) c FROM outbound_timeline "
             "GROUP BY event_type, event_subtype ORDER BY c DESC")
    signal_mix = [{"event_type": r["event_type"], "event_subtype": r["event_subtype"], "n": r["c"]} for r in mix]

    pivot = _rows(
        con, "SELECT host_country, COUNT(DISTINCT company_id) companies, COUNT(*) events "
             "FROM outbound_timeline WHERE host_country IS NOT NULL AND host_country<>'' "
             "AND host_country<>'未披露' GROUP BY host_country ORDER BY events DESC LIMIT 12")
    country_pivot = [
        {"host_country": r["host_country"], "companies": r["companies"], "events": r["events"]} for r in pivot
    ]

    tender_total = con.execute("SELECT COUNT(*) c FROM signal.tender").fetchone()["c"]
    tender_rows = _rows(
        con, "SELECT country, COUNT(*) c FROM signal.tender GROUP BY country ORDER BY c DESC LIMIT 10")
    tenders = {"total": tender_total, "by_country": [{"country": r["country"], "n": r["c"]} for r in tender_rows]}

    # 政策近期公告：优先贸易/关税/救济等出海相关类别，不足再补其它类别
    policy_doc = _rows(
        con, "SELECT title, category, issuer, pub_date, url, source_name, keywords "
             "FROM chain.policy_doc WHERE category IN ('关税','贸易救济','出口管制','制裁','投资','外汇') "
             "ORDER BY COALESCE(NULLIF(pub_date,''), '0000-00-00') DESC LIMIT 8")
    if len(policy_doc) < 8:
        seen_urls = {r["url"] for r in policy_doc}
        more = _rows(
            con, "SELECT title, category, issuer, pub_date, url, source_name, keywords "
                 "FROM chain.policy_doc ORDER BY COALESCE(NULLIF(pub_date,''), '0000-00-00') DESC LIMIT 24")
        for r in more:
            if len(policy_doc) >= 8:
                break
            if r["url"] not in seen_urls:
                policy_doc.append(r)
                seen_urls.add(r["url"])
    recent = []
    for r in policy_doc:
        title = r["title"]
        if not title:
            try:
                kws = json.loads(r["keywords"]) if r["keywords"] else []
                title = "、".join(kws) if kws else None
            except Exception:
                title = None
        if not title:
            title = "%s · %s" % (r["issuer"] or r["source_name"] or "政策", r["category"] or "政策")
        recent.append({"title": title, "category": r["category"], "issuer": r["issuer"],
                       "pub_date": r["pub_date"], "url": r["url"]})

    states = []
    for r in _rows(con, "SELECT policy_key, name, current_code, current_state, regulator, state_ladder "
                        "FROM chain.policy_state ORDER BY policy_key"):
        label = r["current_code"]
        try:
            ladder = json.loads(r["state_ladder"]) if r["state_ladder"] else []
            for step in ladder:
                if step.get("code") == r["current_code"]:
                    label = step.get("label") or label
                    break
        except Exception:
            pass
        states.append({
            "policy_key": r["policy_key"], "name": r["name"],
            "current_code": r["current_code"], "current_label": label, "regulator": r["regulator"],
        })

    return {
        "timeline_monthly": timeline_monthly,
        "signal_mix": signal_mix,
        "country_pivot": country_pivot,
        "tenders": tenders,
        "policy": {"recent": recent, "states": states},
    }


def build_flows_payload(con) -> dict[str, Any]:
    """组装物流 / 资金流 / 信息流三流 payload。"""
    capital = _capital(con)
    cb_period = capital["crossborder"]["period"]
    cum_period = capital["fx_settlement"]["period"]
    return {
        "schema": "compass.v4.flows/1",
        "generated_at": _now_iso(),
        "logistics": _build_logistics(con),
        "capital": capital,
        "info": _info(con),
        "notes": [
            f"资金流为 SAFE 分地区月度口径（亿美元），最新月份 {cb_period}；结售汇为累计期（{cum_period}）。",
            "跨境收支月度同比（yoy）需去年同期同口径数据，库内未提供，相关字段置 null。",
            "港口吞吐为 IMF PortWatch AIS 到港船舶艘次快照；咽喉点为当日通行艘次，二者不可混算。",
            "ODI 金额为公告披露区间（low/high，美元），未披露事件单列，不参与金额求和。",
        ],
    }


if __name__ == "__main__":
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from 数据分析模块.app.db import open_v4

    with open_v4() as con:
        p = build_flows_payload(con)
        print(json.dumps({
            "schema": p["schema"],
            "logistics_summary": p["logistics"]["summary"],
            "chokepoints": len(p["logistics"]["chokepoints"]),
            "freight_routes": len(p["logistics"]["freight_routes"]),
            "crossborder_regions": len(p["capital"]["crossborder"]["regions"]),
            "crossborder_series": len(p["capital"]["crossborder"]["series"]),
            "settlement_regions": len(p["capital"]["fx_settlement"]["regions"]),
            "fx_majors": len(p["capital"]["fx"]["majors"]),
            "shibor": len(p["capital"]["rates"]["shibor"]),
            "odi_by_country": len(p["capital"]["odi"]["by_country"]),
            "policy_states": len(p["info"]["policy"]["states"]),
            "policy_recent": len(p["info"]["policy"]["recent"]),
        }, ensure_ascii=False, indent=2))
