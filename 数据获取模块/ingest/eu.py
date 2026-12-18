# -*- coding: utf-8 -*-
"""EU public procurement (TED) collector.

Why this source matters for a Chinese-outbound intelligence product: TED is the
only fully structured, machine-readable, *deadline-bearing* tender feed covering
27+ European markets. Middle East portals are HTML scrapers; the World Bank API
covers multilateral lending; TED covers the third leg — developed-market public
buyers with published budgets.

API: ``POST https://api.ted.europa.eu/v3/notices/search`` (no key, JSON in/out).
Query language treats ``classification-cpv`` and ``publication-date`` as filters,
so we pull a narrow CPV set over a recent window and keep only notices whose
deadline is still in the future.
"""
from __future__ import annotations

import json
import time
from datetime import date, timedelta
from typing import Any

from 数据分析模块.core.config import AS_OF
from 数据分析模块.core.db import insert, utc_now
from 数据分析模块.core.evidence import EvidenceWriter, seal_dataset
from 数据分析模块.core.net import Fetcher
from 数据分析模块.core.normalize import clean_text, parse_date, stable_id

API = "https://api.ted.europa.eu/v3/notices/search"

FIELDS = [
    "publication-number", "notice-title", "buyer-name", "buyer-country",
    "place-of-performance", "deadline-receipt-tender-date-lot", "publication-date",
    "notice-type", "classification-cpv", "total-value", "links",
]

# 只看中资承包商/设备商真正能参与的品类，避免把 70 万条公告全拉下来
CPV_GROUPS = {
    "45000000": "工程建设", "45200000": "房建与土木", "45230000": "公路铁路管线",
    "45240000": "水务工程", "45250000": "能源与工业装置", "31000000": "电气设备",
    "42000000": "工业机械", "09000000": "油气产品", "34000000": "运输设备",
    "48000000": "软件与系统", "71000000": "工程与咨询服务", "33000000": "医疗设备",
}

# 检索只跑这 5 组：施工/水务/能源装置/电气/机械。
# 咨询、医疗、软件、运输设备虽在映射表里（供行业归类用），但把机会池摊薄，
# 第一阶段不纳入检索——宁可少而可谈，不要多而无关。
CPV_CORE = ["45000000", "45200000", "45230000", "45240000", "45250000",
            "31000000", "42000000"]

ISO3_CN = {
    "AUT": "奥地利", "BEL": "比利时", "BGR": "保加利亚", "HRV": "克罗地亚", "CYP": "塞浦路斯",
    "CZE": "捷克", "DNK": "丹麦", "EST": "爱沙尼亚", "FIN": "芬兰", "FRA": "法国",
    "DEU": "德国", "GRC": "希腊", "HUN": "匈牙利", "IRL": "爱尔兰", "ITA": "意大利",
    "LVA": "拉脱维亚", "LTU": "立陶宛", "LUX": "卢森堡", "MLT": "马耳他", "NLD": "荷兰",
    "POL": "波兰", "PRT": "葡萄牙", "ROU": "罗马尼亚", "SVK": "斯洛伐克", "SVN": "斯洛文尼亚",
    "ESP": "西班牙", "SWE": "瑞典", "NOR": "挪威", "CHE": "瑞士", "ISL": "冰岛",
    "TUR": "土耳其", "SRB": "塞尔维亚", "UKR": "乌克兰", "GBR": "英国", "MNE": "黑山",
    "MKD": "北马其顿", "ALB": "阿尔巴尼亚", "BIH": "波黑", "XKX": "科索沃",
}

TYPE_CN = {
    "cn-standard": "合同公告", "cn-desg": "设计公告", "pin-only": "意向公告",
    "pin-buyer": "采购意向", "can-standard": "授标公告", "can-desg": "授标（设计）",
    "veat": "自愿事前透明", "corr": "更正公告", "tin-only": "招标预告",
}


def _pick(multilingual: Any) -> str:
    """TED 的文本字段是多语言字典，优先英文，退而取第一个非空值。"""
    if isinstance(multilingual, str):
        return multilingual
    if not isinstance(multilingual, dict):
        return ""
    for key in ("eng", "en", "mul"):
        vals = multilingual.get(key)
        if isinstance(vals, list) and vals:
            return clean_text(vals[0])
        if isinstance(vals, str) and vals:
            return clean_text(vals)
    for vals in multilingual.values():
        if isinstance(vals, list) and vals:
            return clean_text(vals[0])
        if isinstance(vals, str) and vals:
            return clean_text(vals)
    return ""


def _date(value: Any) -> str:
    s = str(value or "").strip()
    return (parse_date(s[:10]) or "") if s else ""


def fetch(days: int = 45, limit: int = 900, page_size: int = 100,
          verbose: bool = True) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    f = Fetcher("eu_ted", min_interval=0.5, timeout=40, retries=2, save=True,
                headers={"Accept": "application/json", "Content-Type": "application/json"})
    end = date.fromisoformat(AS_OF)
    start = end - timedelta(days=max(1, days))
    cpv = "(" + ", ".join(CPV_CORE) + ")"
    # 只要**还在招**的公告类型：合同公告/设计公告/采购意向。
    # 授标公告（can-*）是"谁赢了"的情报，不属于机会池，留给后续竞争分析，不进本项目线。
    query = ("publication-date >= %s AND publication-date <= %s AND classification-cpv IN %s "
             "AND notice-type IN (cn-standard, cn-desg, pin-buyer)"
             % (start.strftime("%Y%m%d"), end.strftime("%Y%m%d"), cpv))
    out: list[dict[str, Any]] = []
    token = ""
    page = 1
    fails = 0
    kept_total = 0
    meta = {"query": query, "pages": 0, "total": 0, "requests": 0, "http": [], "skipped_pages": []}
    while kept_total < limit:
        payload: dict[str, Any] = {"query": query, "fields": FIELDS, "limit": page_size, "page": page}
        if token:
            payload["iterationNextToken"] = token
        r = f.post_json(API, payload, suffix="json")
        # TED 的网关偶发 SSL EOF/422，单页失败不该废掉整轮：重试 3 次后跳页继续
        for attempt in range(3):
            if r.ok:
                break
            time.sleep(1.5 * (attempt + 1))
            r = f.post_json(API, payload, suffix="json")
        meta["requests"] += 1
        meta["http"].append(r.status)
        if not r.ok:
            fails += 1
            meta["skipped_pages"].append({"page": page, "error": (r.error or r.status)})
            if fails >= 5:
                meta["error"] = r.error or ("HTTP %s" % r.status)
                break
            page += 1
            token = ""
            continue
        fails = 0
        try:
            j = r.json()
        except Exception as e:  # noqa: BLE001
            meta["error"] = "JSON 解析失败: %s" % e
            break
        meta["pages"] += 1
        meta["total"] = j.get("totalNoticeCount") or meta["total"]
        notices = j.get("notices") or []
        if not notices:
            break
        for n in notices:
            rec = _normalize(n)
            if rec:
                out.append(rec)
                kept_total += 1
        # 每 5 页落一次盘：TED 单页响应大、耗时长，中途失败也不能把已抓到的一起丢掉
        if page % 5 == 0:
            _append_cache(out)
            out = []
        token = j.get("iterationNextToken") or ""
        page += 1
        if not token and len(notices) < page_size:
            break
        if verbose and page % 5 == 0:
            print("    ted page %-3d kept %-5d (total %s)" % (page, kept_total, meta["total"]), flush=True)
    if out:
        _append_cache(out)
    meta["stats"] = f.stats()
    meta["kept"] = kept_total
    return out, meta


def _normalize(n: dict[str, Any]) -> dict[str, Any] | None:
    pub_no = clean_text(n.get("publication-number"))
    if not pub_no:
        return None
    deadline = ""
    for d in (n.get("deadline-receipt-tender-date-lot") or []):
        deadline = _date(d)
        if deadline:
            break
    if deadline and deadline < AS_OF:
        return None            # 已截标的不进机会池
    countries = [ISO3_CN.get(clean_text(c).upper(), clean_text(c).upper())
                 for c in (n.get("buyer-country") or [])]
    seen: list[str] = []
    for c in countries:
        if c and c not in seen:
            seen.append(c)
    countries = seen[:3]
    cpvs = [clean_text(c) for c in (n.get("classification-cpv") or [])]
    sector = ""
    for c in cpvs:
        if c[:2] + "000000" in CPV_GROUPS:
            sector = CPV_GROUPS[c[:2] + "000000"]
            break
    if not sector and cpvs:
        sector = CPV_GROUPS.get(cpvs[0][:2] + "000000", "")
    value = n.get("total-value")
    amount_text = ""
    if isinstance(value, (int, float)) and value > 0:
        amount_text = "€%.1fM" % (value / 1_000_000.0)
    links = n.get("links") or {}
    url = "https://ted.europa.eu/en/notice/%s" % pub_no
    return {
        "notice_id": "TED_%s" % pub_no,
        "bank": "EU TED（欧盟公共采购）",
        "project_name": _pick(n.get("notice-title"))[:300] or pub_no,
        "project_id": pub_no,
        "notice_type": TYPE_CN.get(clean_text(n.get("notice-type")), clean_text(n.get("notice-type"))),
        "country": "、".join(countries),
        "sector": sector or "工程建设",
        "deadline": deadline,
        "published_at": _date(n.get("publication-date")),
        "url": url,
        "amount_text": amount_text,
        "grade": "L1",
        "open_flag": 1 if (deadline and deadline >= AS_OF) else 0,
        "due_soon": 1 if (deadline and AS_OF <= deadline <= (date.fromisoformat(AS_OF) + timedelta(days=90)).isoformat()) else 0,
        "raw_json": json.dumps({"cpv": cpvs[:4], "value": value, "links": list(links)[:3]},
                               ensure_ascii=False),
    }


def _cache_path():
    from 数据分析模块.core.config import CACHE_DIR
    return CACHE_DIR / "ted_notices.jsonl"


def read_cache() -> list[dict[str, Any]]:
    path = _cache_path()
    if not path.exists():
        return []
    out = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except Exception:
                continue
    return out


def _append_cache(rows: list[dict[str, Any]]) -> int:
    """落地区与公告流同构：先按 notice_id 去重，再追加，保证可重复运行。"""
    path = _cache_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    seen = {r["notice_id"] for r in read_cache()}
    added = 0
    with path.open("a", encoding="utf-8") as fh:
        for r in rows:
            if r["notice_id"] in seen:
                continue
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
            seen.add(r["notice_id"])
            added += 1
    return added


def cache_is_fresh(hours: float = 6.0) -> bool:
    import time as _t
    path = _cache_path()
    return path.exists() and (_t.time() - path.stat().st_mtime) < hours * 3600


def ingest(conn, writer: EvidenceWriter, days: int = 45, limit: int = 3000,
           refresh: bool = False, verbose: bool = True) -> dict[str, Any]:
    """把 TED 公告写进仓库。缓存新鲜时直接用落地区，避免每次构建都重抓。"""
    meta: dict[str, Any] = {}
    if refresh or not cache_is_fresh():
        rows, meta = fetch(days=days, limit=limit, verbose=verbose)
        _append_cache(rows)
    rows = read_cache()
    written = 0
    for r in rows:
        ev = writer.add(
            "eu_ted", source_file=r["url"], sheet=r["notice_type"], row_no=None,
            url=r["url"], captured_at=utc_now(), reliability="L1 TED 官方 API",
            excerpt=r["project_name"][:200],
            raw={"notice_id": r["notice_id"], "deadline": r["deadline"], "cpv": r["sector"]},
        )
        insert(conn, "mdb_notices", {**r, "evidence_id": ev})
        written += 1
    stats = {
        "rows": written, "pages": meta.get("pages"), "total_available": meta.get("total"),
        "requests": meta.get("stats", {}).get("requests"),
        "deadline_open": sum(1 for r in rows if r["open_flag"]),
        "due_soon": sum(1 for r in rows if r["due_soon"]),
        "countries": len({c for r in rows for c in r["country"].split("、") if c}),
        "query": meta.get("query", ""),
        "source": "cache" if not meta else "live_api",
        "error": meta.get("error", ""),
    }
    if written:
        insert(conn, "datasets", {
            "dataset_id": "eu_ted", "name": "欧盟公共采购公告（TED API）",
            "kind": "tender", "path": "数据存储模块/cache/ted_notices.jsonl",
            "sheet": "EU 27+ 扩展国",
            "rows": written, "fields_json": json.dumps(FIELDS, ensure_ascii=False),
            "captured_at": utc_now(), "as_of": AS_OF, "sha256": "",
            "confidence": "高（L1 官方结构化 API）",
            "integration_mode": "live_api + landing_zone",
            "notes": "CPV 定向（施工/水务/能源装置/电气/机械）且只保留仍在招标的公告；原始响应在 数据存储模块/raw/eu_ted/。",
        })
        seal_dataset(conn, writer, "eu_ted", stats)
    return stats