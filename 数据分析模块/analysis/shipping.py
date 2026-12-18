# -*- coding: utf-8 -*-
"""港航分析层：把 08_chain（港口、咽喉、贸易流、运价、LPI）转成可交互地图数据。

所有数字均在调用时从 数据存储模块/database/08_chain.sqlite3 实时计算；
不写死任何业务数值。口径说明：
  - 港口 `total/types` 是 IMF PortWatch 的 AIS 船舶到港快照（艘次），不是吨位吞吐；
  - 咽喉 `total/types` 是当日通行艘次，`capacity` 是当日通行载重吨容量；
  - 贸易流是 UN Comtrade 年度国家间 flow（仅中国有伙伴国拆分），不是港口 OD。
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

CST = timezone(timedelta(hours=8))

PORT_TYPES = [
    {"key": "total", "label": "全部船型", "color": "#1d4e89", "column": "vessel_total"},
    {"key": "container", "label": "集装箱", "color": "#2563eb", "column": "vessel_container"},
    {"key": "dry_bulk", "label": "干散货", "color": "#b45309", "column": "vessel_dry_bulk"},
    {"key": "general_cargo", "label": "杂货", "color": "#0e7c66", "column": "vessel_general_cargo"},
    {"key": "roro", "label": "滚装", "color": "#7c3aed", "column": "vessel_roro"},
    {"key": "tanker", "label": "油轮", "color": "#b0432f", "column": "vessel_tanker"},
]
TYPE_KEYS = [t["key"] for t in PORT_TYPES if t["key"] != "total"]
TYPE_COLORS = {t["key"]: t["color"] for t in PORT_TYPES}
TYPE_LABELS = {t["key"]: t["label"] for t in PORT_TYPES}

CONTINENT_ZH = {
    "Asia & Pacific": "亚太",
    "Europe": "欧洲",
    "North America": "北美",
    "South America": "南美",
    "Africa": "非洲",
    "Oceania": "大洋洲",
}

# 28 个 PortWatch 海上咽喉点坐标（数据源未带坐标，按地理坐标静态补齐；仅用于地图定位）
CHOKEPOINT_META: dict[str, dict[str, Any]] = {
    "Suez Canal": {"lat": 30.45, "lon": 32.35, "country": "Egypt", "route": "红海—地中海"},
    "Panama Canal": {"lat": 9.08, "lon": -79.68, "country": "Panama", "route": "太平洋—大西洋"},
    "Bosporus Strait": {"lat": 41.12, "lon": 29.08, "country": "Türkiye", "route": "黑海—地中海"},
    "Bab el-Mandeb Strait": {"lat": 12.58, "lon": 43.33, "country": "Yemen / Djibouti", "route": "红海—亚丁湾"},
    "Malacca Strait": {"lat": 2.50, "lon": 101.40, "country": "Malaysia / Indonesia", "route": "印度洋—太平洋"},
    "Strait of Hormuz": {"lat": 26.60, "lon": 56.50, "country": "Iran / Oman", "route": "波斯湾出口"},
    "Cape of Good Hope": {"lat": -34.36, "lon": 18.47, "country": "South Africa", "route": "好望角绕行"},
    "Gibraltar Strait": {"lat": 35.95, "lon": -5.60, "country": "Spain / Morocco", "route": "地中海—大西洋"},
    "Dover Strait": {"lat": 51.00, "lon": 1.50, "country": "UK / France", "route": "英吉利海峡"},
    "Oresund Strait": {"lat": 55.80, "lon": 12.80, "country": "Denmark / Sweden", "route": "波罗的海出口"},
    "Taiwan Strait": {"lat": 24.50, "lon": 119.50, "country": "China", "route": "东海—南海"},
    "Korea Strait": {"lat": 34.00, "lon": 128.50, "country": "Korea / Japan", "route": "东海—日本海"},
    "Tsugaru Strait": {"lat": 41.50, "lon": 140.50, "country": "Japan", "route": "日本海—太平洋"},
    "Luzon Strait": {"lat": 20.50, "lon": 121.00, "country": "Philippines / Taiwan", "route": "南海—太平洋"},
    "Lombok Strait": {"lat": -8.50, "lon": 115.70, "country": "Indonesia", "route": "爪哇海—印度洋"},
    "Ombai Strait": {"lat": -8.40, "lon": 125.00, "country": "Indonesia / Timor-Leste", "route": "印尼贯穿流"},
    "Bohai Strait": {"lat": 38.30, "lon": 120.80, "country": "China", "route": "渤海出口"},
    "Torres Strait": {"lat": -10.00, "lon": 142.50, "country": "Australia / Papua New Guinea", "route": "珊瑚海—阿拉弗拉海"},
    "Sunda Strait": {"lat": -6.00, "lon": 105.50, "country": "Indonesia", "route": "爪哇海—印度洋"},
    "Makassar Strait": {"lat": -2.00, "lon": 118.00, "country": "Indonesia", "route": "苏拉威西—加里曼丹"},
    "Magellan Strait": {"lat": -53.50, "lon": -70.50, "country": "Chile / Argentina", "route": "大西洋—太平洋"},
    "Yucatan Channel": {"lat": 21.70, "lon": -85.50, "country": "Mexico / Cuba", "route": "墨西哥湾出口"},
    "Windward Passage": {"lat": 19.80, "lon": -73.80, "country": "Cuba / Haiti", "route": "加勒比海"},
    "Mona Passage": {"lat": 18.50, "lon": -67.80, "country": "Puerto Rico / Dominican Rep.", "route": "加勒比海"},
    "Balabac Strait": {"lat": 7.80, "lon": 117.00, "country": "Philippines / Malaysia", "route": "南海—苏禄海"},
    "Bering Strait": {"lat": 65.80, "lon": -169.00, "country": "Russia / USA", "route": "北冰洋—太平洋"},
    "Mindoro Strait": {"lat": 12.50, "lon": 120.80, "country": "Philippines", "route": "南海—苏禄海"},
    "Kerch Strait": {"lat": 45.30, "lon": 36.50, "country": "Russia / Ukraine", "route": "亚速海出口"},
}

# UN Comtrade 伙伴国/报告国中心点（用于国家间贸易流向线，仅名称匹配，不含争议边界含义）
COUNTRY_CENTROIDS: dict[str, tuple[float, float, str]] = {
    "China": (35.86, 104.20, "CHN"),
    "Australia": (-25.27, 133.78, "AUS"),
    "Brazil": (-14.24, -51.93, "BRA"),
    "Indonesia": (-0.79, 113.92, "IDN"),
    "Saudi Arabia": (23.89, 45.08, "SAU"),
    "Canada": (56.13, -106.35, "CAN"),
    "Germany": (51.17, 10.45, "DEU"),
    "Japan": (36.20, 138.25, "JPN"),
    "Korea": (35.91, 127.77, "KOR"),
    "Russia": (61.52, 105.32, "RUS"),
    "South Africa": (-30.56, 22.94, "ZAF"),
    "United States": (37.09, -95.71, "USA"),
    "World": (0.0, 0.0, "WLD"),
}
COUNTRY_ZH = {
    "China": "中国", "Australia": "澳大利亚", "Brazil": "巴西", "Indonesia": "印度尼西亚",
    "Saudi Arabia": "沙特阿拉伯", "Canada": "加拿大", "Germany": "德国", "Japan": "日本",
    "Korea": "韩国", "Russia": "俄罗斯", "South Africa": "南非", "United States": "美国", "World": "全球",
}


def _now_iso() -> str:
    return datetime.now(CST).isoformat(timespec="seconds")


def _num(v):
    if v is None or v == "":
        return None
    try:
        f = float(v)
        if f != f:  # NaN
            return None
        return int(f) if f.is_integer() else f
    except Exception:
        return None


def _int(v) -> int:
    n = _num(v)
    return int(n) if n is not None else 0


def _r(v, nd=4):
    return None if v is None else round(float(v), nd)


def _rows(con, sql: str, params=()) -> list[dict]:
    return [dict(r) for r in con.execute(sql, params).fetchall()]


def _port_dict(row: dict) -> dict:
    types = {
        "container": _int(row.get("vessel_container")),
        "dry_bulk": _int(row.get("vessel_dry_bulk")),
        "general_cargo": _int(row.get("vessel_general_cargo")),
        "roro": _int(row.get("vessel_roro")),
        "tanker": _int(row.get("vessel_tanker")),
    }
    industries = [row.get(k) for k in ("industry_top1", "industry_top2", "industry_top3") if row.get(k)]
    return {
        "id": row.get("portid"),
        "name": row.get("portname") or row.get("fullname"),
        "fullname": row.get("fullname") or row.get("portname"),
        "country": row.get("country") or "",
        "iso3": row.get("iso3") or "",
        "continent": row.get("continent") or "",
        "continent_zh": CONTINENT_ZH.get(row.get("continent") or "", row.get("continent") or ""),
        "locode": row.get("locode") or "",
        "lat": _r(row.get("lat")),
        "lon": _r(row.get("lon")),
        "total": _int(row.get("vessel_total")),
        "types": types,
        "industries": industries,
        "import_share": _r(row.get("share_country_maritime_import")),
        "export_share": _r(row.get("share_country_maritime_export")),
        "evidence": row.get("evidence_id") or "",
    }


def port_detail(con, portid: str) -> dict | None:
    row = con.execute("SELECT * FROM chain.port_master WHERE portid = ?", (portid,)).fetchone()
    if row is None:
        return None
    p = _port_dict(dict(row))
    p["raw"] = {k: row[k] for k in row.keys() if k not in ("lat", "lon")}
    return p


def build_shipping_map(con) -> dict:
    """Assemble the map-ready shipping payload from 08_chain (read-only)."""
    # ---- ports -------------------------------------------------------------
    port_rows = _rows(con, "SELECT * FROM chain.port_master")
    ports = []
    for r in port_rows:
        p = _port_dict(r)
        if p["lat"] is None or p["lon"] is None:
            continue
        ports.append(p)
    ports.sort(key=lambda p: p["total"], reverse=True)
    for i, p in enumerate(ports, 1):
        p["rank"] = i

    type_totals = {"total": sum(p["total"] for p in ports)}
    for k in TYPE_KEYS:
        type_totals[k] = sum(p["types"][k] for p in ports)

    # 国家/地区汇总
    c_total, c_ports, c_iso, c_continent = Counter(), Counter(), {}, {}
    for p in ports:
        c = p["country"]
        c_total[c] += p["total"]
        c_ports[c] += 1
        c_iso[c] = p["iso3"]
        c_continent[c] = p["continent_zh"]
    all_calls = type_totals["total"] or 1
    top_countries = [
        {
            "country": c, "country_zh": c, "iso3": c_iso.get(c, ""), "continent_zh": c_continent.get(c, ""),
            "ports": c_ports[c], "total": c_total[c], "share": round(c_total[c] / all_calls, 4),
        }
        for c, _ in c_total.most_common(10)
    ]
    top10_share = round(sum(c_total[c] for c, _ in c_total.most_common(10)) / all_calls, 4)

    # 分船型 TOP 港口（右侧榜单直接消费）
    top_ports: dict[str, list[dict]] = {}
    for t in PORT_TYPES:
        k, col = t["key"], t["column"]
        ranked = sorted(ports, key=lambda p: (p["total"] if k == "total" else p["types"][k]), reverse=True)[:10]
        top_ports[k] = [
            {
                "id": p["id"], "name": p["name"], "country": p["country"], "iso3": p["iso3"],
                "total": p["total"], "value": p["total"] if k == "total" else p["types"][k],
                "industry": p["industries"][0] if p["industries"] else "",
            }
            for p in ranked
        ]

    # ---- chokepoints -------------------------------------------------------
    chk_rows = _rows(
        con,
        "SELECT chokepoint_id, chokepoint, date, n_container, n_dry_bulk, n_general_cargo, n_roro, "
        "n_tanker, n_total, capacity_container, capacity_dry_bulk, capacity_general_cargo, "
        "capacity_roro, capacity_tanker, capacity, evidence_id FROM chain.chokepoint_daily "
        "ORDER BY chokepoint_id, date",
    )
    by_chk: dict[str, list[dict]] = defaultdict(list)
    for r in chk_rows:
        by_chk[r["chokepoint_id"]].append(r)

    chokepoints = []
    for cid, rows in by_chk.items():
        if not rows:
            continue
        name = rows[-1]["chokepoint"]
        meta = CHOKEPOINT_META.get(name, {"lat": 0.0, "lon": 0.0, "country": "", "route": ""})
        window = rows[-60:]
        last30 = rows[-30:]
        latest = rows[-1]

        def _row_total(x):
            return _int(x.get("n_total"))

        avg30 = sum(_row_total(x) for x in last30) / max(len(last30), 1)
        latest_total = _row_total(latest)
        change = round((latest_total - avg30) / avg30 * 100, 1) if avg30 > 0 else None
        vals = [_row_total(x) for x in window]
        mean = sum(vals) / len(vals) if vals else 0
        var = sum((v - mean) ** 2 for v in vals) / len(vals) if vals else 0
        std = var ** 0.5
        zscore = round((latest_total - mean) / std, 2) if std > 0 else None
        series = []
        for x in window:
            series.append({
                "d": x["date"],
                "total": _row_total(x),
                "container": _int(x.get("n_container")),
                "dry_bulk": _int(x.get("n_dry_bulk")),
                "general_cargo": _int(x.get("n_general_cargo")),
                "roro": _int(x.get("n_roro")),
                "tanker": _int(x.get("n_tanker")),
            })
        ctypes = {
            "container": _int(latest.get("n_container")),
            "dry_bulk": _int(latest.get("n_dry_bulk")),
            "general_cargo": _int(latest.get("n_general_cargo")),
            "roro": _int(latest.get("n_roro")),
            "tanker": _int(latest.get("n_tanker")),
        }
        cap_types = {
            "container": _int(latest.get("capacity_container")),
            "dry_bulk": _int(latest.get("capacity_dry_bulk")),
            "general_cargo": _int(latest.get("capacity_general_cargo")),
            "roro": _int(latest.get("capacity_roro")),
            "tanker": _int(latest.get("capacity_tanker")),
        }
        chokepoints.append({
            "id": cid, "name": name, "country": meta["country"], "route": meta["route"],
            "lat": meta["lat"], "lon": meta["lon"],
            "date": latest["date"], "total": latest_total,
            "capacity": _int(latest.get("capacity")),
            "types": ctypes, "capacity_types": cap_types,
            "avg30": round(avg30, 1), "change_pct": change, "zscore": zscore,
            "max60": max(vals) if vals else 0, "min60": min(vals) if vals else 0,
            "series": series, "evidence": latest.get("evidence_id") or "",
        })
    chokepoints.sort(key=lambda c: c["total"], reverse=True)
    for i, c in enumerate(chokepoints, 1):
        c["rank"] = i
    watch = sorted(
        [c for c in chokepoints if c["change_pct"] is not None],
        key=lambda c: abs(c["change_pct"]), reverse=True,
    )[:6]
    chokepoint_watch = [
        {"id": c["id"], "name": c["name"], "country": c["country"], "total": c["total"],
         "avg30": c["avg30"], "change_pct": c["change_pct"], "zscore": c["zscore"]}
        for c in watch
    ]

    # ---- trade flows -------------------------------------------------------
    flow_rows = _rows(
        con,
        "SELECT period, reporter, partner, flow_desc, commodity_zh, "
        "SUM(value_usd) AS value_usd, SUM(net_wgt_kg) AS net_wgt_kg, MAX(evidence_id) AS evidence_id "
        "FROM chain.commodity_trade_flow WHERE freq = 'A' AND partner != 'World' "
        "AND period IN ('2024','2025') GROUP BY period, reporter, partner, flow_desc, commodity_zh "
        "ORDER BY period, value_usd DESC",
    )
    flows = []
    for r in flow_rows:
        rp, pt = r["reporter"], r["partner"]
        a = COUNTRY_CENTROIDS.get(rp)
        b = COUNTRY_CENTROIDS.get(pt)
        if not a or not b:
            continue
        val = _num(r.get("value_usd")) or 0
        if val <= 0:
            continue
        flows.append({
            "period": str(r["period"]), "reporter": rp, "reporter_zh": COUNTRY_ZH.get(rp, rp),
            "partner": pt, "partner_zh": COUNTRY_ZH.get(pt, pt),
            "flow": r["flow_desc"], "commodity": r["commodity_zh"] or "未分类",
            "value_usd": round(float(val), 2), "net_wgt_kg": round(float(_num(r.get("net_wgt_kg")) or 0), 2),
            "from": [a[0], a[1]], "to": [b[0], b[1]],
            "from_iso3": a[2], "to_iso3": b[2],
            "evidence": r.get("evidence_id") or "",
        })
    flow_years = sorted({f["period"] for f in flows})
    flow_commodities = sorted({f["commodity"] for f in flows})
    flow_partners = sorted({f["partner"] for f in flows})

    # 2024（完整年度）中国伙伴国口径的极简洞察
    trade_insight: dict[str, Any] = {"period": "2024", "flows_total": len([f for f in flows if f["period"] == "2024"])}
    y24 = [f for f in flows if f["period"] == "2024"]
    for flow_name, key in (("进口", "import"), ("出口", "export")):
        sub = [f for f in y24 if f["flow"] == flow_name]
        by_partner, by_comm = defaultdict(float), defaultdict(float)
        for f in sub:
            by_partner[f["partner"]] += f["value_usd"]
            by_comm[f["commodity"]] += f["value_usd"]
        tot = sum(by_partner.values()) or 1
        trade_insight[key] = {
            "value_usd": sum(by_partner.values()),
            "top_partners": [
                {"partner": k, "partner_zh": COUNTRY_ZH.get(k, k), "value_usd": v, "share": round(v / tot, 4)}
                for k, v in sorted(by_partner.items(), key=lambda kv: kv[1], reverse=True)[:5]
            ],
            "top_commodities": [
                {"commodity": k, "value_usd": v, "share": round(v / tot, 4)}
                for k, v in sorted(by_comm.items(), key=lambda kv: kv[1], reverse=True)[:5]
            ],
        }

    # ---- freight index & LPI ----------------------------------------------
    fr_rows = _rows(
        con, "SELECT index_type, section, route, period, value, change FROM chain.freight_index "
             "ORDER BY index_type, period DESC, route",
    )
    freight_latest: dict[str, Any] = {"by_type": {}, "routes": []}
    seen_head = set()
    for r in fr_rows:
        it = r["index_type"]
        val = _num(r.get("value"))
        if val is None:
            continue
        if it not in seen_head and r["section"] == "综合":
            seen_head.add(it)
            freight_latest["by_type"][it] = {
                "index_type": it, "route": r["route"], "period": r["period"], "value": val,
                "change": _num(r.get("change")),
            }
    # 最新一期的 CCFI 分航线
    ccfi = [r for r in fr_rows if r["index_type"] == "CCFI" and r["section"] == "分航线"]
    if ccfi:
        latest_period = max(r["period"] for r in ccfi)
        freight_latest["routes"] = [
            {"route": r["route"], "period": r["period"], "value": _num(r.get("value")), "change": _num(r.get("change"))}
            for r in ccfi if r["period"] == latest_period
        ]

    lpi_rows = _rows(
        con, "SELECT country, country_iso3, year, score FROM chain.lpi_score "
             "WHERE indicator_code = 'LP.LPI.OVRL.XQ' ORDER BY score DESC, country LIMIT 12",
    )
    lpi = [{"country": r["country"], "iso3": r["country_iso3"], "year": r["year"], "score": _r(r["score"], 2)} for r in lpi_rows]

    return {
        "schema": "compass.v4.shipping/1",
        "meta": {
            "generated_at": _now_iso(),
            "as_of": max((p.get("date") or "" for p in chokepoints), default=""),
            "sources": ["ds_imf_portwatch_ports", "ds_imf_portwatch_chokepoints", "ds_un_comtrade_commodity_flows", "ds_sse_freight_index", "ds_wb_lpi"],
            "notes": [
                "港口吞吐为 IMF PortWatch AIS 到港船舶艘次快照（按船型），不是吨位吞吐；不同港口统计窗口一致但不等于年吞吐。",
                "海上咽喉点为当日通行艘次与载重吨容量，卡口不等于港口，不可与港口吞吐混算。",
                "贸易流向线为 UN Comtrade 年度国家间贸易额（仅中国有伙伴国拆分），非港口 OD。",
                "咽喉点经纬度由地理坐标静态补齐；港口经纬度来自 PortWatch。",
            ],
            "type_meta": [{"key": t["key"], "label": t["label"], "color": t["color"]} for t in PORT_TYPES],
            "flow_years": flow_years,
            "flow_commodities": flow_commodities,
            "flow_partners": flow_partners,
            "flow_directions": ["进口", "出口"],
        },
        "summary": {
            "ports_total": len(ports),
            "countries_total": len(c_total),
            "port_calls_total": type_totals["total"],
            "type_totals": type_totals,
            "top_countries": top_countries,
            "top10_country_share": top10_share,
            "chokepoints_total": len(chokepoints),
            "chokepoint_latest_total": sum(c["total"] for c in chokepoints),
            "trade_flows_2024": len(y24),
        },
        "type_meta": [{"key": t["key"], "label": t["label"], "color": t["color"]} for t in PORT_TYPES],
        "ports": ports,
        "top_ports": top_ports,
        "chokepoints": chokepoints,
        "chokepoint_watch": chokepoint_watch,
        "flows": flows,
        "trade_insight": trade_insight,
        "freight": freight_latest,
        "lpi": lpi,
    }


def shipping_summary(con) -> dict:
    data = build_shipping_map(con)
    return {
        "schema": data["schema"],
        "meta": data["meta"],
        "summary": data["summary"],
        "top_countries": data["summary"]["top_countries"],
        "chokepoint_watch": data["chokepoint_watch"],
        "trade_insight": data["trade_insight"],
        "freight": data["freight"],
        "lpi": data["lpi"],
    }


if __name__ == "__main__":
    import json
    import sys
    from pathlib import Path

    ROOT = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(ROOT))
    from 数据分析模块.app.db import open_v4

    with open_v4() as con:
        print(json.dumps(shipping_summary(con), ensure_ascii=False, indent=2))