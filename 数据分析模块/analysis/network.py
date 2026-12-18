# -*- coding: utf-8 -*-
"""企业关联图谱 + 全球供应链链条分析层（契约 compass.v4.graph/1, compass.v4.chain/1）。

只读 v4 库；图谱剔除港交所中央结算、证券金融、基金/资管通道等名义持有人噪声。
供应链链条全部来自 chain 域表与 company_360，规则映射在模块常量中显式注明；
CSV 不可读时 top_oei 退化为空数组，不得报错。
"""
from __future__ import annotations

import csv
import json
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

CST = timezone(timedelta(hours=8))

ROOT = Path(__file__).resolve().parents[2]
CSV_PATH = ROOT / "数据分析模块" / "分析产物" / "企业出海识别" / "out" / "企业出海评分_全量.csv"

# 名义持有人 / 通道噪声关键词（命中即剔除，不进入图谱；含中英文）
NOISE_HOLDER_KEYWORDS = [
    "香港中央结算", "中国证券金融", "证券投资基金", "资产管理", "证券－", "证券-",
    "社保基金", "保险产品", "信托计划", "私募基金", "公募基金", "券商",
    "HKSCC", "NOMINEES LIMITED", "CLEARING NOMINEES", "中央结算",
]

# 商品 → 相关行业规则映射（非官方行业分类，显式标注为规则映射）
INDUSTRY_MAP: dict[str, list[str]] = {
    "原油": ["化石能源", "基础化工", "公用事业"],
    "液化天然气": ["公用事业", "化石能源"],
    "烟煤": ["化石能源", "钢铁", "公用事业"],
    "铁矿石（未烧结）": ["钢铁", "有色金属"],
    "铁矿石（烧结）": ["钢铁", "有色金属"],
    "铜矿砂": ["有色金属"],
    "精炼铜（阴极）": ["有色金属", "电气设备", "电子设备"],
    "未锻轧铝（非合金）": ["有色金属"],
    "大豆": ["食品饮料", "农林牧渔"],
    "玉米": ["食品饮料", "农林牧渔"],
    "棕榈油": ["食品饮料", "农林牧渔"],
    "尿素": ["基础化工", "农林牧渔"],
}

# policy_key / scope_commodity 关键字兜底匹配
POLICY_KEYWORD_HINTS = {
    "原油": ["crude", "oil"], "液化天然气": ["lng", "gas"], "烟煤": ["coal"],
    "大豆": ["soy"], "玉米": ["corn", "maize", "grain"], "棕榈油": ["palm"],
    "尿素": ["urea"], "精炼铜（阴极）": ["copper", "carbon"], "未锻轧铝（非合金）": ["aluminium", "carbon"],
}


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


def _is_noise(holder_name: str | None) -> bool:
    if not holder_name:
        return True
    return any(k in holder_name for k in NOISE_HOLDER_KEYWORDS)


# ---------------------------------------------------------------- 企业图谱
def _load_score_index() -> dict[str, dict[str, Any]]:
    """读取出海评分 CSV，按 company_id 索引；任何失败返回空 dict。"""
    idx: dict[str, dict[str, Any]] = {}
    try:
        with open(CSV_PATH, encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh)
            for raw in reader:
                sec = (raw.get("secucode") or "").strip()
                if not sec:
                    continue
                idx["CN:" + sec] = {
                    "oei": _num(raw.get("oei")), "strategy": (raw.get("strategy") or "").strip() or None,
                    "name": (raw.get("name") or "").strip() or None,
                    "overseas_ratio": _num(raw.get("overseas_ratio")),
                }
    except Exception:
        return {}
    return idx


def _company_meta_map(con) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    try:
        for r in con.execute("SELECT * FROM company_360"):
            d = dict(r)
            out[d["company_id"]] = d
            code = d["secucode"].split(".")[0] if d.get("secucode") else None
            if code:
                out[code] = d
    except Exception:
        pass
    return out


def company_graph(con, company_id: str, limit: int = 12) -> dict[str, Any] | None:
    """单公司关联图谱；company_id 不存在于 company_360 返回 None。"""
    meta = _company_meta_map(con)
    center = meta.get(company_id) or meta.get(company_id.replace("CN:", ""))
    if center is None:
        return None
    cid = center["company_id"]
    score = _load_score_index().get(cid, {})

    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []

    # ---- 中心节点 ----
    center_sub = " · ".join(x for x in [center.get("industry_l1"), center.get("stage_label")] if x)
    center_detail_rows = [
        ["阶段", center.get("stage_label")],
        ["境外占比", center.get("overseas_ratio") if center.get("overseas_ratio") is not None else score.get("overseas_ratio")],
        ["OEI", score.get("oei")],
        ["战略", score.get("strategy")],
    ]
    center_node = {
        "id": "co:" + cid, "kind": "company", "label": center.get("name"),
        "sub": center_sub, "weight": 1.0, "company_id": cid,
        "link": "#/company/" + cid.replace(":", "%3A"),
        "detail": {"title": center.get("name"), "rows": center_detail_rows},
    }
    nodes.append(center_node)

    # ---- 股东（最新报告期，ratio>=1，剔除通道噪声） ----
    latest_date = con.execute(
        "SELECT MAX(end_date) d FROM master.company_shareholder WHERE company_id=?", (cid,)).fetchone()["d"]
    holders = []
    if latest_date:
        holders = [
            dict(r) for r in con.execute(
                "SELECT holder_name, holder_code, holder_type, ratio, shares_type, rank "
                "FROM master.company_shareholder WHERE company_id=? AND end_date=? "
                "ORDER BY rank ASC", (cid, latest_date))
        ]
    holders = [h for h in holders if not _is_noise(h.get("holder_name")) and (_num(h.get("ratio")) or 0) >= 1]
    holders = holders[: min(5, max(1, limit - 7))]

    holder_codes_in_period: dict[str, int] = defaultdict(int)
    if latest_date:
        for r in con.execute(
            "SELECT holder_code, COUNT(DISTINCT company_id) c FROM master.company_shareholder "
            "WHERE end_date=? GROUP BY holder_code", (latest_date,)):
            holder_codes_in_period[r["holder_code"]] = r["c"]

    rank1_org = None
    for h in holders:
        ratio = _num(h.get("ratio")) or 0.0
        hid = "sh:" + (h.get("holder_name") or "")
        nodes.append({
            "id": hid, "kind": "shareholder", "label": h.get("holder_name"),
            "sub": f"持股 {ratio}%", "weight": ratio,
            "detail": {
                "title": h.get("holder_name"),
                "rows": [["持股公司数", holder_codes_in_period.get(h.get("holder_code"), 0)],
                         ["角色", h.get("shares_type")]],
            },
        })
        edges.append({"source": hid, "target": "co:" + cid, "kind": "hold",
                      "label": f"持股 {ratio}%", "weight": ratio})
        if h.get("holder_type") == "org" and rank1_org is None:
            rank1_org = h

    # ---- 兄弟公司（同一控股股东持有的其他公司） ----
    siblings: list[dict[str, Any]] = []
    if rank1_org and rank1_org.get("holder_code"):
        code = rank1_org["holder_code"]
        sib_rows = _rows(
            con, "SELECT company_id, holder_code, ratio, end_date FROM master.company_shareholder "
                 "WHERE holder_code=?", (code,))
        latest_by_co: dict[str, dict[str, Any]] = {}
        for r in sib_rows:
            cur = latest_by_co.get(r["company_id"])
            if cur is None or r["end_date"] > cur["end_date"]:
                latest_by_co[r["company_id"]] = r
        for sib_cid, r in latest_by_co.items():
            if sib_cid == cid:
                continue
            sib_meta = meta.get(sib_cid)
            if sib_meta is None:
                continue
            ratio = _num(r.get("ratio")) or 0.0
            siblings.append({"meta": sib_meta, "ratio": ratio})
        siblings.sort(key=lambda x: -x["ratio"])
        siblings = siblings[: min(6, max(0, limit - 7 - len(holders)))]

    for sib in siblings:
        sm = sib["meta"]
        sid = "co:" + sm["company_id"]
        nodes.append({
            "id": sid, "kind": "company", "label": sm.get("name"),
            "sub": f"同受 {rank1_org.get('holder_name')} 控股", "weight": sib["ratio"],
            "company_id": sm["company_id"], "link": "#/company/" + sm["company_id"].replace(":", "%3A"),
            "detail": {"title": sm.get("name"),
                       "rows": [["行业", sm.get("industry_l1")], ["持股比例", sib["ratio"]]]},
        })
        edges.append({"source": "co:" + cid, "target": sid, "kind": "sibling",
                      "label": "同一控股股东", "weight": sib["ratio"]})

    # ---- 海外国家节点（国别暴露优先，回退 ODI 公告） ----
    country_events: dict[str, int] = defaultdict(int)
    try:
        for r in _rows(con, "SELECT host_country, event_count FROM odi.country_exposure WHERE company_id=?",
                       (cid,)):
            if r["host_country"]:
                country_events[r["host_country"]] += int(r["event_count"] or 0)
    except Exception:
        pass
    if not country_events:
        try:
            for r in _rows(con, "SELECT host_country, COUNT(*) c FROM odi.odi_event WHERE company_id=? "
                                "GROUP BY host_country", (cid,)):
                if r["host_country"] and r["host_country"] != "未披露":
                    country_events[r["host_country"]] += int(r["c"] or 0)
        except Exception:
            pass
    country_events = {k: v for k, v in country_events.items() if k and k != "未披露"}
    country_list = sorted(country_events.items(), key=lambda kv: -kv[1])[:6]
    for country, n in country_list:
        ct_id = "ct:" + country
        nodes.append({
            "id": ct_id, "kind": "country", "label": country,
            "sub": f"事件 {n} 起", "weight": n,
            "detail": {"title": country, "rows": [["事件数", n], ["来源", "ODI 公告 / 国别暴露"]]},
        })
        edges.append({"source": "co:" + cid, "target": ct_id, "kind": "country",
                      "label": f"海外事件 {n}", "weight": n})

    # ---- 行业节点 ----
    industry = center.get("industry_l1")
    peers = 0
    if industry:
        peers = con.execute("SELECT COUNT(*) c FROM company_360 WHERE industry_l1=?", (industry,)).fetchone()["c"]
        ind_id = "ind:" + industry
        nodes.append({
            "id": ind_id, "kind": "industry", "label": industry,
            "sub": f"同行 {peers} 家", "weight": peers,
            "detail": {"title": industry, "rows": [["行业", industry], ["公司家数", peers]]},
        })
        edges.append({"source": "co:" + cid, "target": ind_id, "kind": "industry",
                      "label": "同行业", "weight": peers})

    return {
        "schema": "compass.v4.graph/1",
        "center": {"id": "co:" + cid, "kind": "company", "label": center.get("name"), "company_id": cid},
        "nodes": nodes,
        "edges": edges,
        "stats": {"shareholders": len(holders), "siblings": len(siblings),
                  "countries": len(country_list), "executives": 0, "industry_peers": peers},
        "notes": [
            "关联关系来自 F10 十大股东（最新报告期）与公开公告，仅代表股权/业务关联，不构成信用或风险判断。",
            "已剔除港交所中央结算等名义持有人与公募/券商通道噪声。",
        ],
    }


# ---------------------------------------------------------------- 供应链链条
def _norm_price_name(name: str | None) -> str:
    return (name or "").replace("**", "").strip().lower()


def _price_lookup(con) -> dict[str, dict[str, Any]]:
    """商品名（归一化）-> 最新价格记录与 12 个月前记录。"""
    out: dict[str, dict[str, Any]] = {}
    rows = _rows(con, "SELECT commodity, period, value, unit FROM chain.commodity_price")
    by_comm: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        by_comm[r["commodity"]].append(r)
    for name, lst in by_comm.items():
        lst.sort(key=lambda x: x["period"] or "")
        latest = lst[-1]
        prior = None
        try:
            ly, lm = int(latest["period"][:4]), int(latest["period"][5:7])
            py, pm = (ly - 1, lm + 11) if lm == 1 else (ly, lm - 1)
            prior_period = f"{py}M{pm:02d}"
            for r in lst:
                if r["period"] == prior_period:
                    prior = r
        except Exception:
            prior = None
        chg = None
        if prior and _num(prior["value"]) not in (None, 0):
            chg = round((_num(latest["value"]) - _num(prior["value"])) / _num(prior["value"]) * 100, 2)
        out[_norm_price_name(name)] = {"series": name, "unit": latest["unit"],
                                        "period": latest["period"], "value": _num(latest["value"]),
                                        "chg_12m_pct": chg}
    return out


def _match_price(series_name: str, price_idx: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
    if not series_name:
        return None
    key = _norm_price_name(series_name)
    if key in price_idx:
        return price_idx[key]
    for k, v in price_idx.items():
        if key and (key in k or k in key):
            return v
    return None


def _policy_for(hs6_list: list[str], commodity_key: str | None, commodity_zh: str,
                policy_rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    hints = POLICY_KEYWORD_HINTS.get(commodity_zh, [])
    for p in policy_rows:
        scope_hs: list[str] = []
        scope_comm: list[str] = []
        try:
            scope_hs = json.loads(p["scope_hs6"]) if p["scope_hs6"] else []
            scope_comm = json.loads(p["scope_commodity"]) if p["scope_commodity"] else []
        except Exception:
            pass
        if any(h in scope_hs for h in hs6_list):
            matched = True
        elif commodity_key and commodity_key in scope_comm:
            matched = True
        elif any(h and h in (p["policy_key"] or "") for h in hints):
            matched = True
        else:
            matched = False
        if not matched:
            continue
        label = p["current_code"]
        try:
            ladder = json.loads(p["state_ladder"]) if p["state_ladder"] else []
            for step in ladder:
                if step.get("code") == p["current_code"]:
                    label = step.get("label") or label
                    break
        except Exception:
            pass
        return {"policy_key": p["policy_key"], "name": p["name"],
                "state_code": p["current_code"], "state_label": label, "regulator": p["regulator"]}
    return None


def supply_chain_payload(con) -> dict[str, Any]:
    """12 个商品的「资源国 → 进口 → 政策 → 物流 → 出口/行业企业」链条数据。"""
    # 参数映射表：hs6 -> param
    param_rows = _rows(con, "SELECT commodity_key, name_zh, hs6, pink_sheet_series, series_unit FROM chain.commodity_param_map")
    param_by_hs: dict[str, dict[str, Any]] = {}
    for p in param_rows:
        try:
            hs_list = json.loads(p["hs6"]) if p["hs6"] else []
        except Exception:
            hs_list = []
        for h in hs_list:
            param_by_hs[h] = p

    policy_rows = _rows(con, "SELECT policy_key, name, regulator, scope_hs6, scope_commodity, "
                             "current_code, state_ladder FROM chain.policy_state")
    price_idx = _price_lookup(con)

    # 贸易流：中国视角，年度
    flow_rows = _rows(
        con, "SELECT period, reporter, partner, flow_desc, commodity_zh, hs6, "
             "SUM(value_usd) value_usd, SUM(net_wgt_kg) net_wgt_kg "
             "FROM chain.commodity_trade_flow WHERE freq='A' AND reporter='China' "
             "AND period IN ('2024','2025') GROUP BY period, reporter, partner, flow_desc, commodity_zh, hs6")

    by_comm: dict[str, list[dict[str, Any]]] = defaultdict(list)
    comm_hs: dict[str, list[str]] = {}
    for r in flow_rows:
        by_comm[r["commodity_zh"]].append(r)
        if r["hs6"] and r["hs6"] not in comm_hs.setdefault(r["commodity_zh"], []):
            comm_hs[r["commodity_zh"]].append(r["hs6"])

    score_idx = _load_score_index()
    # 行业公司家数与 OEI 排序
    industry_company: dict[str, list[dict[str, Any]]] = defaultdict(list)
    try:
        for r in con.execute("SELECT company_id, name, industry_l1, industry_l2 FROM company_360"):
            d = dict(r)
            industry_company[d["industry_l1"]].append(d)
    except Exception:
        pass

    # 港口：按国家取 vessel_total 最高港口
    port_by_country: dict[str, dict[str, Any]] = {}
    for p in _rows(con, "SELECT portname, country, vessel_total FROM chain.port_master"):
        cur = port_by_country.get(p["country"])
        if cur is None or (p["vessel_total"] or 0) > (cur["vessel_total"] or 0):
            port_by_country[p["country"]] = p

    commodities: list[dict[str, Any]] = []
    for comm_zh, rows in by_comm.items():
        hs6_list = comm_hs.get(comm_zh, [])
        param = next((param_by_hs[h] for h in hs6_list if h in param_by_hs), None)
        key = param["commodity_key"] if param else comm_zh

        def world_val(period: str, flow: str) -> float | None:
            for r in rows:
                if r["period"] == period and r["flow_desc"] == flow and r["partner"] == "World":
                    return _num(r["value_usd"])
            return None

        import_usd = world_val("2025", "进口")
        export_usd = world_val("2025", "出口")
        import_prev = world_val("2024", "进口")
        export_prev = world_val("2024", "出口")

        def yoy(cur: float | None, prev: float | None) -> float | None:
            if cur is None or prev in (None, 0):
                return None
            return round((cur - prev) / prev * 100, 2)

        def partners(flow: str, top: int) -> list[dict[str, Any]]:
            base = import_usd if flow == "进口" else export_usd
            lst = [r for r in rows if r["period"] == "2025" and r["flow_desc"] == flow and r["partner"] != "World"]
            lst.sort(key=lambda r: -(_num(r["value_usd"]) or 0))
            out = []
            for r in lst[:top]:
                v = _num(r["value_usd"])
                out.append({"partner": r["partner"], "value_usd": v,
                            "share": round(v / base, 4) if v is not None and base else None})
            return out

        # 单价（美元/吨）：sum(value)/sum(net_wgt_kg)*1000
        imp = [r for r in rows if r["period"] == "2025" and r["flow_desc"] == "进口" and r["partner"] != "World"]
        sum_val = sum(_num(r["value_usd"]) or 0 for r in imp)
        sum_wgt = sum(_num(r["net_wgt_kg"]) or 0 for r in imp)
        unit_import = round(sum_val / sum_wgt * 1000, 2) if sum_wgt > 0 else None
        exp = [r for r in rows if r["period"] == "2025" and r["flow_desc"] == "出口" and r["partner"] != "World"]
        ev_val = sum(_num(r["value_usd"]) or 0 for r in exp)
        ev_wgt = sum(_num(r["net_wgt_kg"]) or 0 for r in exp)
        unit_export = round(ev_val / ev_wgt * 1000, 2) if ev_wgt > 0 else None

        price = _match_price(param["pink_sheet_series"] if param else "", price_idx)

        policy = _policy_for(hs6_list, key, comm_zh, policy_rows)
        industries = INDUSTRY_MAP.get(comm_zh, [])

        peer_by_id: dict[str, dict[str, Any]] = {}
        for ind in industries:
            for p in industry_company.get(ind, []):
                if p["company_id"] in peer_by_id:
                    continue
                sc = score_idx.get(p["company_id"], {})
                peer_by_id[p["company_id"]] = {"company_id": p["company_id"], "name": p["name"],
                                               "oei": sc.get("oei"), "strategy": sc.get("strategy")}
        peer_companies = sorted(peer_by_id.values(), key=lambda x: -(x["oei"] or -1))
        count = len(peer_companies)
        top_oei = peer_companies[:5]

        imp_partners = partners("进口", 6)
        partner_ports = []
        for p in imp_partners[:3]:
            port = port_by_country.get(p["partner"])
            if port:
                partner_ports.append({"country": p["partner"], "port": port["portname"],
                                      "total": port["vessel_total"]})

        commodities.append({
            "key": key, "name": comm_zh, "hs6": hs6_list,
            "import_usd": import_usd, "export_usd": export_usd, "import_usd_prev": import_prev,
            "import_yoy_pct": yoy(import_usd, import_prev), "export_yoy_pct": yoy(export_usd, export_prev),
            "import_partners": imp_partners, "export_partners": partners("出口", 5),
            "unit_value_usd_t": {"import": unit_import, "export": unit_export},
            "price": price,
            "policy": policy,
            "industries": industries,
            "companies": {"count": count, "top_oei": top_oei},
            "logistics": {"partner_ports": partner_ports},
        })

    # 保证 key 唯一：铁矿石（未烧结 / 烧结）共用同一 param commodity_key，用 hs6 后缀区分
    seen_keys: set[str] = set()
    for c in commodities:
        k = c["key"]
        if k in seen_keys:
            suffix = c["hs6"][0] if c.get("hs6") else str(len(seen_keys) + 1)
            k = "%s_%s" % (k, suffix)
        c["key"] = k
        seen_keys.add(k)

    commodities.sort(key=lambda c: -(c["import_usd"] or 0))

    return {
        "schema": "compass.v4.chain/1",
        "generated_at": _now_iso(),
        "notes": [
            "贸易流为中国视角（reporter='China'）；World 行为合计口径；伙伴国份额不含 World。",
            "行业映射为规则映射（商品→行业），非官方分类。",
            "单价按伙伴行合计值/合计净重折算（美元/吨）；净重缺失时置 null。",
        ],
        "commodities": commodities,
    }


if __name__ == "__main__":
    import sys

    sys.path.insert(0, str(ROOT))
    from 数据分析模块.app.db import open_v4

    with open_v4() as con:
        g = company_graph(con, "CN:300308.SZ")
        print(json.dumps({"nodes": len(g["nodes"]), "edges": len(g["edges"]), "stats": g["stats"]},
                          ensure_ascii=False, indent=2))
        s = supply_chain_payload(con)
        print(json.dumps({"commodities": len(s["commodities"]),
                          "first": s["commodities"][0]["name"],
                          "first_import": s["commodities"][0]["import_usd"]},
                         ensure_ascii=False, indent=2))
