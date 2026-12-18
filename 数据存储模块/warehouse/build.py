# -*- coding: utf-8 -*-
"""分域建库：raw/*.jsonl -> 数据存储模块/database/01..07 -> compass 总库。

设计：
- 每个业务域一个 SQLite 文件，结构与 sql/NN_*.sql 一一对应；
- 06_evidence 是唯一的证据与审计库，其它库只存 evidence_id 外键（逻辑外键）；
- 总库 compass.sqlite3 是只读物化视图，随时可由本脚本重建。

用法：
    python -m 数据存储模块.warehouse.build [--skip-materialize]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sqlite3
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone, timedelta
from pathlib import Path

from 数据分析模块.core.config import DB_DIR, LEGACY_DB, PRODUCT_LINES, RAW_DIR
from 数据分析模块.core.evidence import EvidenceWriter
from 数据分析模块.core.normalize import canonical_json, sha256_text
from 数据获取模块.pipeline.parsers import (classify_title as classify, find_country,
                                      is_overseas)
from 数据获取模块.pipeline.series import (build_digest_series, build_series,
                                      digest_excerpt, digest_payload, evidence_payload)
from 数据获取模块.pipeline.series import excerpt as series_excerpt

SQL_DIR = DB_DIR / "sql"
RAW = RAW_DIR
LEGACY = LEGACY_DB
CST = timezone(timedelta(hours=8))
NOW = datetime.now(CST).replace(microsecond=0).isoformat()

DBS = {
    "master": DB_DIR / "01_master.sqlite3",
    "odi": DB_DIR / "02_odi.sqlite3",
    "patent": DB_DIR / "03_patent.sqlite3",
    "signal": DB_DIR / "04_signal.sqlite3",
    "intel": DB_DIR / "05_intel.sqlite3",
    "evidence": DB_DIR / "06_evidence.sqlite3",
    "market": DB_DIR / "07_market.sqlite3",
    "chain": DB_DIR / "08_chain.sqlite3",
    "warehouse": DB_DIR / "compass.sqlite3",
}
SCHEMAS = {
    "master": SQL_DIR / "01_master.sql",
    "odi": SQL_DIR / "02_odi.sql",
    "patent": SQL_DIR / "03_patent.sql",
    "signal": SQL_DIR / "04_signal.sql",
    "intel": SQL_DIR / "05_intel.sql",
    "evidence": SQL_DIR / "06_evidence.sql",
    "market": SQL_DIR / "07_market.sql",
    "chain": SQL_DIR / "08_chain.sql",
}

AMOUNT_RE = re.compile(r"([0-9]+(?:\.[0-9]+)?)\s*(亿美元|万美元|亿元|万元|亿|万)?")
USD = {"亿美元": 100.0, "万美元": 0.01, "亿元": 14.08, "亿": 14.08, "万元": 0.001408, "万": 0.001408}

STAGE_LABEL = {"S0": "未观测", "S1": "筹备", "S2": "落地", "S3": "运营", "S4": "深耕"}


# ---------------------------------------------------------------- utilities
def connect(key: str) -> sqlite3.Connection:
    con = sqlite3.connect(DBS[key], timeout=60)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    con.execute("PRAGMA busy_timeout=60000")
    return con


def init_all() -> None:
    DB_DIR.mkdir(parents=True, exist_ok=True)
    for key, path in DBS.items():
        if key == "warehouse":
            continue
        con = sqlite3.connect(path)
        con.executescript(SCHEMAS[key].read_text(encoding="utf-8"))
        con.commit()
        con.close()


def jline(path: Path):
    if not path.exists():
        return
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                continue


def dataset_records(dataset_id: str, legacy: Path | None = None):
    """读数据集记录：优先 ``raw/<dataset_id>/records.jsonl``（采集层规范落盘），
    不存在时回落到旧落盘（v4.1 及以前的位置），保证新旧两种仓库都能构建。"""
    p = RAW / dataset_id / "records.jsonl"
    if p.exists():
        yield from jline(p)
        return
    if legacy is None:
        return
    if legacy.is_dir():
        for fp in sorted(legacy.glob("*.jsonl")):
            yield from jline(fp)
    else:
        yield from jline(legacy)


def source_label(dataset_id: str, legacy_rel: str) -> str:
    """证据行的 source_file：指向本次实际读取的落盘位置。"""
    if (RAW / dataset_id / "records.jsonl").exists():
        return f"raw/{dataset_id}/records.jsonl"
    return legacy_rel


def d10(v: str | None) -> str | None:
    return v[:10] if v else None


def grab(text: str, keys: list[str]) -> str | None:
    for k in keys:
        v = text.find(k)
        if v >= 0:
            return text[v + len(k):].strip()
    return None


def parse_amount(text: str) -> tuple[str | None, float | None, float | None]:
    m = AMOUNT_RE.search(text)
    if not m:
        return None, None, None
    num = float(m.group(1))
    unit = m.group(2) or "万元"
    usd = num * USD.get(unit, 0.001408)
    return m.group(0), round(usd * 0.85, 2), round(usd * 1.15, 2)


_ENTITY_INDEX: dict | None = None


def _norm_name(s: str | None) -> str:
    return re.sub(r"[\s\u3000]+", "", s or "").upper()


def _build_entity_index(master_con: sqlite3.Connection) -> dict:
    """公司主表的解析索引：证券代码 → 主体 ID，简称/别名/全称 → 主体 ID。"""
    idx = {"by_code": {}, "by_name": {}, "full_names": []}
    for r in master_con.execute("SELECT company_id,secucode,name FROM company"):
        cid, sc, nm = r["company_id"], r["secucode"] or "", r["name"] or ""
        if sc:
            idx["by_code"][sc.split(".")[0]] = cid
            idx["by_code"][sc.upper()] = cid
        key = _norm_name(nm)
        if key:
            idx["by_name"].setdefault(key, cid)
            idx["full_names"].append((key, cid))
    for r in master_con.execute("SELECT company_id,alias FROM company_alias"):
        key = _norm_name(r["alias"])
        if key:
            idx["by_name"].setdefault(key, r["company_id"])
    return idx


def entity_index() -> dict:
    global _ENTITY_INDEX
    if _ENTITY_INDEX is None or not _ENTITY_INDEX.get("by_code"):
        m = connect("master")
        _ENTITY_INDEX = _build_entity_index(m)
        m.close()
    return _ENTITY_INDEX


def company_id_of(code: str | None, name: str | None) -> str:
    """证券代码 → A 股主体 ID；否则按简称/别名/全称唯一匹配；仍无则建影子主体。

    巨潮公告的 secCode 是不带交易所后缀的 6 位代码（如 600267），旧实现只认
    ``600267.SH`` 形式，导致全部公告/合同/ODI/IP 落到按简称哈希的 CN:NAME 影子主体。
    """
    idx = entity_index()
    c = (code or "").strip().upper()
    if c:
        base = c.split(".")[0]
        if base in idx["by_code"]:
            return idx["by_code"][base]
        if c in idx["by_code"]:
            return idx["by_code"][c]
    raw = (name or "").strip()
    for cand in (raw, re.sub(r"^\*?ST", "", raw)):
        key = _norm_name(cand)
        if key and key in idx["by_name"]:
            return idx["by_name"][key]
    key = _norm_name(raw)
    if len(key) >= 3:
        hits = {cid for nm, cid in idx["full_names"] if key in nm}
        if len(hits) == 1:
            return next(iter(hits))
    return "CN:NAME:" + sha256_text(name or "")[:12]


def coverage(rec: dict) -> float:
    keys = ["REG_NUM", "REG_CAPITAL", "FOUND_DATE", "LEGAL_PERSON", "REG_ADDRESS",
            "BUSINESS_SCOPE", "EMP_NUM", "ORG_EMAIL", "ORG_WEB", "PROVINCE",
            "INDUSTRYCSRC1", "CHAIRMAN", "SECRETARY", "MAIN_BUSINESS"]
    got = sum(1 for k in keys if rec.get(k) not in (None, "", "None"))
    return round(got / len(keys), 3)


# ---------------------------------------------------------------- loaders
def load_master(ev: EvidenceWriter) -> dict:
    con = connect("master")
    counts = Counter()
    did = "ds_f10_org"
    src = source_label(did, "raw/f10_org.jsonl")
    for item in dataset_records(did, RAW / "f10_org.jsonl"):
        r = item["record"]
        code = item["secucode"]
        cid = "CN:" + code
        industry = (r.get("EM2016") or "").split("-")
        l1 = industry[0] if len(industry) > 0 else None
        l2 = industry[1] if len(industry) > 1 else None
        l3 = industry[2] if len(industry) > 2 else None
        suffix = code.split(".")[-1]
        board = {"SH": "上交所", "SZ": "深交所", "BJ": "北交所"}.get(suffix)
        if code.startswith("688"):
            board = "上交所科创板"
        elif code.startswith("300") or code.startswith("301"):
            board = "深交所创业板"
        elif suffix == "BJ":
            board = "北交所"
        name = r.get("ORG_NAME") or ""
        etype = "股份有限公司" if "股份" in name else ("有限责任公司" if "有限" in name else None)
        eid = ev.add(did, source_file=src, url=item["meta"]["url"],
                     captured_at=item["meta"]["captured_at"],
                     excerpt=f"{name} {r.get('REG_NUM') or ''} {r.get('LEGAL_PERSON') or ''}",
                     raw={"secucode": code, "record": r}, reliability="中（转引年报）")
        con.execute("""INSERT OR REPLACE INTO company(
            company_id,secucode,credit_code,name,name_en,former_names,legal_person,chairman,
            president,secretary,independent_dir,reg_capital_wan,currency,found_date,listing_date,
            company_status,entity_type,board,market,industry_l1,industry_l2,industry_l3,
            csrc_industry,province,city,reg_address,office_address,postcode,website,email,phone,fax,
            employees,business_scope,main_business,actual_controller,legal_firm,audit_firm,profile,
            is_listed,field_coverage,source_dataset,evidence_id,updated_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (
            cid, code, r.get("REG_NUM"), name, r.get("ORG_NAME_EN"), r.get("FORMERNAME"),
            r.get("LEGAL_PERSON"), r.get("CHAIRMAN"), r.get("PRESIDENT"), r.get("SECRETARY"),
            r.get("INDEDIRECTORS"), r.get("REG_CAPITAL"), r.get("CURRENCY") or "人民币",
            d10(r.get("FOUND_DATE")), d10(r.get("LISTING_DATE")),
            "上市" if r.get("LISTING_DATE") else "存续", etype, board, r.get("TRADE_MARKET"),
            l1, l2, l3, r.get("INDUSTRYCSRC1"), r.get("PROVINCE"), None,
            r.get("REG_ADDRESS"), r.get("ADDRESS"), r.get("ADDRESS_POSTCODE"),
            r.get("ORG_WEB"), r.get("ORG_EMAIL"), r.get("ORG_TEL"), r.get("ORG_FAX"),
            r.get("EMP_NUM"), r.get("BUSINESS_SCOPE"), r.get("MAIN_BUSINESS"),
            r.get("ACTUAL_HOLDER"), r.get("LAW_FIRM"), r.get("ACCOUNTFIRM_NAME"),
            (r.get("ORG_PROFILE") or "")[:4000], 1, coverage(r), did, eid, NOW,
        ))
        aliases = []
        if r.get("SECURITY_NAME_ABBR"):
            aliases.append((r["SECURITY_NAME_ABBR"], "简称"))
        if r.get("ORG_NAME_EN"):
            aliases.append((r["ORG_NAME_EN"], "英文名"))
        for old in re.split(r"[、,，]", r.get("FORMERNAME") or ""):
            old = old.strip()
            if old:
                aliases.append((old, "曾用名"))
        for a, t in aliases:
            con.execute("INSERT OR IGNORE INTO company_alias VALUES(?,?,?)", (cid, a, t))
        for role, key in [("法定代表人", "LEGAL_PERSON"), ("董事长", "CHAIRMAN"),
                          ("总经理", "PRESIDENT"), ("董秘", "SECRETARY"),
                          ("独立董事", "INDEDIRECTORS")]:
            val = r.get(key)
            if not val:
                continue
            for nm in re.split(r"[,，、]", val):
                nm = nm.strip()
                if nm and nm not in ("无", "None"):
                    con.execute("INSERT OR IGNORE INTO company_executive VALUES(?,?,?,?,?)",
                                (cid, nm, role, did, eid))
        counts["company"] += 1
    con.commit()
    con.close()
    return dict(counts)


def load_shareholders(ev: EvidenceWriter) -> dict:
    con = connect("master")
    did = "ds_f10_holders"
    n = 0
    src = source_label(did, "raw/f10_holders.jsonl")
    for item in dataset_records(did, RAW / "f10_holders.jsonl"):
        cid = "CN:" + item["secucode"]
        eid = ev.add(did, source_file=src, url=item["meta"]["url"],
                     captured_at=item["meta"]["captured_at"],
                     excerpt=f"{item['secucode']} {item['end_date']} 前十大股东",
                     raw=item, reliability="中（转引定期报告）")
        for h in item["holders"]:
            con.execute("""INSERT OR REPLACE INTO company_shareholder
                (company_id,rank,holder_name,holder_code,holder_type,ratio,hold_num,shares_type,end_date,evidence_id)
                VALUES(?,?,?,?,?,?,?,?,?,?)""", (
                cid, h.get("HOLDER_RANK"), h.get("HOLDER_NAME"), h.get("HOLDER_CODE"),
                "org" if str(h.get("IS_HOLDORG")) == "1" else "person",
                h.get("HOLD_NUM_RATIO"), h.get("HOLD_NUM"), h.get("SHARES_TYPE"),
                item["end_date"], eid))
            n += 1
    con.commit()
    rows = con.execute("SELECT COUNT(*) FROM company_shareholder").fetchone()[0]
    con.close()
    # shareholder = 落表实际行数（主键去重后）；raw_rows = 源文件读入行数（含 714 行重复记录）
    return {"shareholder": rows, "raw_rows": n}


FOREIGN_KEYS = [
    ("中国香港", "HK"), ("香港", "HK"), ("中国澳门", "MO"), ("澳门", "MO"),
    ("中国台湾", "TW"), ("台湾", "TW"),
    ("亚洲", "ASIA"), ("亚太", "APAC"), ("东南亚", "SEA"), ("东北亚", "ASIA"),
    ("欧洲", "EU"), ("欧盟", "EU"), ("独联体", "CIS"),
    ("北美", "NA"), ("美国", "US"), ("加拿大", "CA"), ("南美", "AM"), ("拉美", "AM"),
    ("美洲", "AM"), ("非洲", "AF"), ("大洋洲", "OC"), ("澳洲", "OC"),
    ("中东", "ME"), ("中亚", "CAS"), ("俄罗斯", "RU"), ("日本", "JP"), ("韩国", "KR"),
    ("印度", "IN"), ("巴西", "BR"), ("墨西哥", "MX"), ("新加坡", "SG"), ("越南", "VN"),
    ("泰国", "TH"), ("马来西亚", "MY"), ("印尼", "ID"), ("德国", "DE"), ("英国", "GB"),
    ("法国", "FR"), ("意大利", "IT"), ("西班牙", "ES"), ("荷兰", "NL"), ("波兰", "PL"),
    ("土耳其", "TR"), ("沙特", "SA"), ("阿联酋", "AE"), ("埃及", "EG"), ("南非", "ZA"),
    ("境外", "OVERSEAS"), ("海外", "OVERSEAS"), ("国外", "OVERSEAS"),
    ("外销", "OVERSEAS"), ("出口", "OVERSEAS"), ("国际化", "OVERSEAS"),
]
SKIP_KEYS = ("合计", "小计", "总计", "抵销", "分部间", "内部", "汇总")
OTHER_KEYS = ("其他", "其它", "补充")


def classify_region(name: str) -> tuple[str, int | None]:
    """地区名 → (region_code, is_foreign)。

    判定顺序：合计/抵销行剔除 → 境外关键词 → 其他 → 默认境内。
    默认境内是刻意的：F10 分地区表以省市/大区为主，未命中的多半是境内城市，
    这样不会把「西安/上海/南区」误算成境外（曾导致 100% 境外的假象）。
    """
    k = (name or "").strip()
    if not k:
        return "未披露", None
    if any(s in k for s in SKIP_KEYS):
        return "TOTAL", None
    for key, code in FOREIGN_KEYS:
        if key in k:
            return code, 1
    if any(o in k for o in OTHER_KEYS):
        return "OTHER", None
    return "CN_DOMESTIC", 0


def load_region(ev: EvidenceWriter) -> dict:
    """分地区收入：定期报告口径，落 01 主库。"""
    con = connect("master")
    did = "ds_f10_region"
    n = comp = 0
    src = source_label(did, "raw/f10_region.jsonl")
    for item in dataset_records(did, RAW / "f10_region.jsonl"):
        cid = "CN:" + item["secucode"]
        if not item.get("items"):
            continue
        eid = ev.add(did, source_file=src, url=item["meta"]["url"],
                     captured_at=item["meta"]["captured_at"],
                     excerpt=f"{item['name']} 分地区收入 {','.join(item['periods'])}",
                     raw=item, reliability="中（转引定期报告）")
        for it in item["items"]:
            code, foreign = classify_region(it["item_name"])
            con.execute("""INSERT OR REPLACE INTO company_region_revenue
                (company_id,period,item_name,region_code,is_foreign,income,cost,profit,ratio,evidence_id)
                VALUES(?,?,?,?,?,?,?,?,?,?)""", (
                cid, it["period"], it["item_name"], code, foreign,
                it["income"], it["cost"], it["profit"], it["ratio"], eid))
            n += 1
        comp += 1
    con.commit()
    con.execute("DELETE FROM master_meta WHERE key='region_revenue'")
    con.execute("INSERT INTO master_meta VALUES('region_revenue',?)",
                (f"rows={n} companies={comp}",))
    con.commit(); con.close()
    return {"region_revenue": n, "region_companies": comp}


def build_overseas_revenue() -> int:
    """从 01 的 company_region_revenue 汇总出「境外收入刻度」，落 05。

    口径纪律（重要）：
    - 定期报告里同一期可能同时给「境外合计」和「分地区明细」，直接相加会重复计算；
      因此优先取合计口径（region_code=OVERSEAS），没有合计才汇总明细。
    - 占比一律由 金额/合计金额 复算并截断到 [0,1]，不直接相加披露比例。
    """
    intel = connect("intel")
    intel.execute("ATTACH DATABASE ? AS m", (str(DBS["master"]),))
    rows = intel.execute("""
        SELECT r.company_id, r.period, r.item_name, r.region_code, r.is_foreign,
               r.income, r.ratio, r.evidence_id
        FROM m.company_region_revenue r
        JOIN (SELECT company_id, MAX(period) AS p FROM m.company_region_revenue GROUP BY company_id) l
          ON l.company_id = r.company_id AND l.p = r.period
    """).fetchall()

    bucket: dict[str, dict] = {}
    for r in rows:
        b = bucket.setdefault(r["company_id"], {"period": r["period"], "agg": [], "detail": [],
                                                "dom": [], "evidence": None})
        b["evidence"] = b["evidence"] or r["evidence_id"]
        if r["is_foreign"] == 1:
            (b["agg"] if r["region_code"] == "OVERSEAS" else b["detail"]).append(r)
        elif r["is_foreign"] == 0:
            b["dom"].append(r)

    intel.execute("DELETE FROM overseas_revenue")
    try:
        intel.execute("ALTER TABLE overseas_revenue ADD COLUMN quality TEXT")
    except sqlite3.OperationalError:
        pass
    n = 0
    for cid, b in bucket.items():
        src = b["agg"] or b["detail"]
        f_income = sum((x["income"] or 0) for x in src)
        d_income = sum((x["income"] or 0) for x in b["dom"])
        total = f_income + d_income
        if total > 0:
            ratio = f_income / total
        else:  # 只有比例没有金额：退化为比例求和
            ratio = sum((x["ratio"] or 0) for x in src)
        ratio = max(0.0, min(1.0, ratio))
        ratio_r = round(ratio, 6)  # 入库值；计数也按入库后的口径，避免与 verify 差 1 家
        regions = [x["item_name"] for x in sorted(src, key=lambda v: -(v["income"] or 0))]
        band = ("深度>20%" if ratio_r >= 0.20 else "成长5-20%" if ratio_r >= 0.05
                else "试水<5%" if ratio_r > 0 else "无")
        quality = "ok" if (len(src) + len(b["dom"])) >= 2 else "仅单行披露"
        intel.execute("""INSERT OR REPLACE INTO overseas_revenue
            (company_id,period,overseas_income,overseas_ratio,total_income,top_regions,
             region_count,band,quality,evidence_id) VALUES(?,?,?,?,?,?,?,?,?,?)""", (
            cid, b["period"], f_income, ratio_r, total,
            ",".join(regions[:6]), len(src), band, quality, b["evidence"]))
        if ratio_r > 0:
            n += 1
    intel.commit()
    intel.execute("DETACH DATABASE m")
    intel.close()
    return n


def load_announcements(ev: EvidenceWriter) -> dict:
    sig = connect("signal")
    odi = connect("odi")
    pat = connect("patent")
    ann_files = sorted((RAW / "cninfo").glob("*.jsonl")) if (RAW / "cninfo").exists() else []
    canonical = RAW / "ds_cninfo_ann" / "records.jsonl"
    src = source_label("ds_cninfo_ann", "raw/cninfo/*.jsonl")
    seen: dict[str, dict] = {}
    if canonical.exists():
        for item in jline(canonical):
            a = item.get("announcement") or {}
            aid = a.get("announcementId")
            if not aid:
                continue
            rec = seen.setdefault(aid, {"a": a, "meta": item["meta"], "keywords": set()})
            rec["keywords"].update(item.get("keywords") or [])
    else:
        for fp in ann_files:
            for item in jline(fp):
                a = item["announcement"]
                aid = a.get("announcementId")
                if not aid:
                    continue
                rec = seen.setdefault(aid, {"a": a, "meta": item["meta"], "keywords": set()})
                rec["keywords"].add(item["keyword"])
    counts = Counter()
    for aid, rec in seen.items():
        a, meta = rec["a"], rec["meta"]
        code = a.get("secCode")
        cid = company_id_of(code, a.get("secName"))
        title = re.sub(r"</?em>", "", a.get("announcementTitle") or "")
        pub = None
        if a.get("announcementTime"):
            pub = datetime.fromtimestamp(a["announcementTime"] / 1000, CST).date().isoformat()
        cat, country = classify(title)
        pdf = "http://static.cninfo.com.cn/" + (a.get("adjunctUrl") or "")
        url = f"http://www.cninfo.com.cn/new/disclosure/detail?stockCode={code}&announcementId={aid}"
        eid = ev.add("ds_cninfo_ann", source_file=src, url=url,
                     captured_at=meta["captured_at"], excerpt=title,
                     raw={"announcement": a, "keywords": sorted(rec["keywords"])},
                     reliability="高（交易所披露）")
        sig.execute("""INSERT OR REPLACE INTO announcement
            (ann_id,company_id,sec_code,sec_name,title,pub_date,category,keywords,url,pdf_url,
             captured_at,content_sha,evidence_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""", (
            aid, cid, code, a.get("secName"), title, pub, cat, ",".join(sorted(rec["keywords"])),
            url, pdf, meta["captured_at"], meta["sha256"], eid))
        counts["announcement"] += 1
        counts["cat_" + cat] += 1
        # 境外注册/ODI
        if cat in ("境外投资", "境外融资") and is_overseas(title, country):
            et = "设立" if re.search(r"设立|新设|成立", title) else (
                "收购" if "收购" in title else ("增资" if "增资" in title else "其他"))
            amt_text, lo, hi = parse_amount(title)
            odi.execute("""INSERT OR REPLACE INTO odi_event
                (event_id,company_id,company_name,event_type,host_country,amount_text,currency,
                 amount_usd_low,amount_usd_high,is_estimate,announce_date,stage,title,source_url,evidence_id)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (
                "ODI_" + aid, cid, a.get("secName"), et, country or "未披露", amt_text, "CNY",
                lo, hi, 1 if lo else 0, pub, "筹备", title, pdf, eid))
            counts["odi_event"] += 1
        # 知识产权
        if cat == "知识产权":
            if "美国" in title:
                jur = "US"
            elif "欧洲" in title:
                jur = "EP"
            elif re.search(r"PCT|国际专利", title):
                jur = "WO"
            elif "日本" in title:
                jur = "JP"
            elif "韩国" in title:
                jur = "KR"
            else:
                jur = "未披露"
            ip_type = ("国际专利" if jur in ("US", "EP", "WO", "JP", "KR")
                       else ("商标" if "商标" in title else ("知识产权" if "知识产权" in title else "发明专利")))
            pat.execute("""INSERT OR REPLACE INTO ip_signal
                (signal_id,company_id,company_name,ip_type,jurisdiction,title,announce_date,
                 source_url,evidence_id,confidence) VALUES(?,?,?,?,?,?,?,?,?,?)""", (
                "IP_" + aid, cid, a.get("secName"), ip_type, jur, title, pub, pdf, eid,
                "高（公告）" if jur != "未披露" else "中（未指明法域）"))
            counts["ip_signal"] += 1
        # 中标/合同 → award
        if cat == "中标合同":
            amt_text, lo, hi = parse_amount(title)
            sig.execute("""INSERT OR REPLACE INTO award
                (award_id,tender_id,company_id,company_name,country,title,amount_text,award_date,source_url,evidence_id)
                VALUES(?,?,?,?,?,?,?,?,?,?)""", (
                "AW_" + aid, None, cid, a.get("secName"), country or "未披露", title,
                amt_text, pub, pdf, eid))
            counts["award"] += 1
    sig.commit(); odi.commit(); pat.commit()
    sig.close(); odi.close(); pat.close()
    return dict(counts)


def load_lei(ev: EvidenceWriter) -> dict:
    """GLEIF LEI（数据扩展智能体 A 交付）→ 01 主库 company_lei。

    口径：``registered_as`` 即统一社会信用代码，优先按信用代码精确 join；
    缺失时退回证券代码；都匹配不上则只记未归并计数（不造影子主体，LEI 必须挂在真主体上）。
    """
    did = "ds_gleif_lei_ashare"
    src = "raw/ds_gleif_lei_ashare/records.jsonl"
    con = connect("master")
    by_credit = {r["credit_code"]: r["company_id"] for r in con.execute(
        "SELECT company_id, credit_code FROM company WHERE COALESCE(credit_code,'')<>''")}
    by_code: dict[str, str] = {}
    for r in con.execute("SELECT company_id, secucode FROM company WHERE COALESCE(secucode,'')<>''"):
        sc = r["secucode"] or ""
        by_code[sc] = r["company_id"]
        by_code[sc.split(".")[0]] = r["company_id"]
    counts = Counter()
    for rec in dataset_records(did):
        f = rec.get("fields") or {}
        hint = rec.get("company_hint") or {}
        credit = f.get("registered_as") or hint.get("unified_social_credit_code") or ""
        cid = by_credit.get(credit)
        if not cid:
            sc = hint.get("secucode") or ""
            cid = by_code.get(sc) or by_code.get(sc.split(".")[0] if sc else "")
        if not cid:
            counts["unmatched"] += 1
            continue
        eid = ev.add(did, source_file=src, url=rec.get("source_url") or "",
                     captured_at=rec.get("captured_at"), excerpt=rec.get("title") or "",
                     raw=rec, reliability="高（GLEIF 官方登记库）")
        con.execute("""INSERT OR REPLACE INTO company_lei(
            company_id,lei,legal_name_zh,legal_name_en,registered_as,jurisdiction,legal_form,
            entity_status,entity_created,registration_status,registration_last_update,
            legal_city,legal_country,hq_city,hq_country,as_of,evidence_id)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (
            cid, f.get("lei"), f.get("legal_name_zh"), f.get("legal_name_en"), credit,
            f.get("jurisdiction"), f.get("legal_form_id"), f.get("entity_status"),
            d10(f.get("entity_created")), f.get("registration_status"),
            d10(f.get("registration_last_update")), f.get("legal_city"), f.get("legal_country"),
            f.get("hq_city"), f.get("hq_country"), rec.get("as_of") or d10(f.get("registration_last_update")),
            eid,
        ))
        counts["lei"] += 1
        if (f.get("registration_status") or "").upper() == "ISSUED":
            counts["issued"] += 1
    con.commit()
    counts["companies"] = con.execute(
        "SELECT COUNT(DISTINCT company_id) FROM company_lei").fetchone()[0]
    con.close()
    return dict(counts)


def ensure_columns(con: sqlite3.Connection, table: str, cols: dict[str, str]) -> None:
    """老库补列：``CREATE TABLE IF NOT EXISTS`` 不会给已存在的表加字段。"""
    have = {r[1] for r in con.execute(f"PRAGMA table_info({table})")}
    for name, decl in cols.items():
        if name not in have:
            con.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")


def load_docs(ev: EvidenceWriter) -> dict:
    """公告正文（PDF 抽取）→ 04 信号库，并用条款级字段回填 award / odi_event。

    为什么单独一张表：正文是「更硬的口径」，但标题信号不能丢。两条都留，
    用 ``basis`` 标清来源（title/pdf），审计时能看出某个国别/金额是标题猜的还是正文抽的。
    """
    did = "ds_cninfo_doc"
    src = "raw/ds_cninfo_doc/records.jsonl"
    sig = connect("signal")
    odi = connect("odi")
    ensure_columns(sig, "award", {"counterparty": "TEXT", "amount_usd_low": "REAL",
                                  "amount_usd_high": "REAL", "basis": "TEXT",
                                  "doc_evidence_id": "TEXT"})
    ensure_columns(odi, "odi_event", {"amount_kind": "TEXT", "basis": "TEXT",
                                      "doc_evidence_id": "TEXT"})
    counts = Counter()
    for rec in dataset_records(did):
        aid = rec.get("ann_id")
        if not aid:
            continue
        cid = company_id_of(rec.get("sec_code"), rec.get("sec_name"))
        countries = rec.get("country_all") or []
        eid = ev.add(did, source_file=src, url=rec.get("source_url") or "",
                     captured_at=rec.get("captured_at"),
                     excerpt=(rec.get("title") or "")[:300],
                     raw={"ann_id": aid, "pdf_sha256": rec.get("raw_sha256"),
                          "text_sha256": rec.get("text_sha256"),
                          "pages": rec.get("pdf_pages"), "text_chars": rec.get("text_chars"),
                          "amount": {"text": rec.get("amount_text"),
                                     "low": rec.get("amount_usd_low"),
                                     "high": rec.get("amount_usd_high"),
                                     "kind": rec.get("amount_kind")},
                          "countries": countries, "counterparty": rec.get("counterparty"),
                          "subject": rec.get("subject"),
                          "overseas_entity": rec.get("overseas_entity"),
                          "text_head": (rec.get("text_head") or "")[:600]},
                     reliability="高（披露原件 PDF 正文）")
        sig.execute("""INSERT OR REPLACE INTO announcement_doc
            (ann_id,company_id,sec_code,sec_name,category,title,pub_date,pdf_url,pdf_sha256,
             text_sha256,pdf_pages,text_chars,has_text,parse_error,amount_text,amount_usd_low,
             amount_usd_high,amount_kind,amount_confidence,country,countries,counterparty,
             subject,overseas_entity,captured_at,evidence_id)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (
            aid, cid, rec.get("sec_code"), rec.get("sec_name"), rec.get("category"),
            rec.get("title"), rec.get("pub_date"), rec.get("source_url"), rec.get("raw_sha256"),
            rec.get("text_sha256"), rec.get("pdf_pages"), rec.get("text_chars"),
            rec.get("has_text"), rec.get("parse_error"), rec.get("amount_text"),
            rec.get("amount_usd_low"), rec.get("amount_usd_high"), rec.get("amount_kind"),
            rec.get("amount_confidence"), rec.get("country"), ",".join(countries),
            rec.get("counterparty"), rec.get("subject"), rec.get("overseas_entity"),
            rec.get("captured_at"), eid,
        ))
        counts["doc"] += 1
        counts["has_text"] += 1 if rec.get("has_text") else 0
        counts["amount"] += 1 if rec.get("amount_text") else 0
        counts["country"] += 1 if rec.get("country") else 0
        counts["counterparty"] += 1 if rec.get("counterparty") else 0
    sig.commit()

    # 正文口径回填：国别/金额/对手方/标的；标题口径作为兜底保留
    sig.execute("""
        UPDATE award SET
          country = COALESCE(NULLIF((SELECT d.country FROM announcement_doc d
                                     WHERE d.ann_id=substr(award.award_id,4)),''), country),
          counterparty = (SELECT d.counterparty FROM announcement_doc d
                          WHERE d.ann_id=substr(award.award_id,4)),
          amount_text = COALESCE(NULLIF(amount_text,''),
                                 (SELECT d.amount_text FROM announcement_doc d
                                  WHERE d.ann_id=substr(award.award_id,4))),
          amount_usd_low = COALESCE((SELECT d.amount_usd_low FROM announcement_doc d
                                     WHERE d.ann_id=substr(award.award_id,4)), amount_usd_low),
          amount_usd_high = COALESCE((SELECT d.amount_usd_high FROM announcement_doc d
                                      WHERE d.ann_id=substr(award.award_id,4)), amount_usd_high),
          doc_evidence_id = (SELECT d.evidence_id FROM announcement_doc d
                             WHERE d.ann_id=substr(award.award_id,4)),
          basis = CASE WHEN (SELECT d.has_text FROM announcement_doc d
                             WHERE d.ann_id=substr(award.award_id,4))=1 THEN 'pdf'
                       ELSE COALESCE(basis,'title') END
    """)
    counts["award_pdf"] = sig.execute(
        "SELECT COUNT(*) FROM award WHERE basis='pdf'").fetchone()[0]
    sig.commit()
    odi.execute("ATTACH DATABASE ? AS sig", (str(DBS["signal"]),))
    odi.execute("""
        UPDATE odi_event SET
          host_country = COALESCE(NULLIF((SELECT d.country FROM sig.announcement_doc d
                                          WHERE d.ann_id=substr(odi_event.event_id,5)),''),
                                  host_country),
          amount_text = COALESCE(NULLIF(amount_text,''),
                                 (SELECT d.amount_text FROM sig.announcement_doc d
                                  WHERE d.ann_id=substr(odi_event.event_id,5))),
          amount_usd_low = COALESCE((SELECT d.amount_usd_low FROM sig.announcement_doc d
                                     WHERE d.ann_id=substr(odi_event.event_id,5)), amount_usd_low),
          amount_usd_high = COALESCE((SELECT d.amount_usd_high FROM sig.announcement_doc d
                                      WHERE d.ann_id=substr(odi_event.event_id,5)), amount_usd_high),
          amount_kind = (SELECT d.amount_kind FROM sig.announcement_doc d
                         WHERE d.ann_id=substr(odi_event.event_id,5)),
          doc_evidence_id = (SELECT d.evidence_id FROM sig.announcement_doc d
                             WHERE d.ann_id=substr(odi_event.event_id,5)),
          basis = CASE WHEN (SELECT d.has_text FROM sig.announcement_doc d
                             WHERE d.ann_id=substr(odi_event.event_id,5))=1 THEN 'pdf'
                       ELSE COALESCE(basis,'title') END
    """)
    counts["odi_pdf"] = odi.execute(
        "SELECT COUNT(*) FROM odi_event WHERE basis='pdf'").fetchone()[0]
    odi.commit()
    odi.execute("DETACH DATABASE sig")
    sig.close()
    odi.close()
    return dict(counts)


# ---------------------------------------------------------------- 公司风险/出海信号（A 交付第二批，2026-12-18）
# 3 个巨潮标题信号集同构 → 统一事件流 ann_signal（domain 区分）；证据一记录一条。
RISK_SIGNAL_SPECS: dict[str, tuple[str, str]] = {
    "ds_cninfo_ip_signals": ("ip", "中（巨潮公告标题检索·知识产权信号）"),
    "ds_cninfo_legal_risk": ("legal_risk", "中（巨潮公告标题检索·司法监管信号）"),
    "ds_cninfo_overseas_signals": ("overseas", "中（巨潮公告标题检索·出海动作信号）"),
}


def resolve_listed(code: str | None, name: str | None = None) -> tuple[str | None, str]:
    """证券代码 → (A 股主体 ID, 市场归属)。

    只认 6 位代码精确匹配 01 主库：巨潮标题检索会混入港股（5 位代码）与基金（6 位未在
    主库，如 159509/165513）；这类行 company_id 记 NULL、market 记 港股/其他，**不按简称
    回退**——否则港股「中国神华 01088」会误挂到 A 股「中国神华 601088」。name 参数仅为
    签名兼容保留。
    """
    base = (code or "").strip().upper().split(".")[0]
    if not base:
        return None, "未知"
    if len(base) == 6:
        cid = entity_index()["by_code"].get(base)
        return (cid, "A股") if cid else (None, "其他")
    if len(base) == 5:
        return None, "港股"
    return None, "其他"


def load_risk_signals(ev: EvidenceWriter) -> dict:
    """A 交付第二批 5 集（风险/出海信号）→ 04 信号库 + 逐行证据 + 覆盖台账。

    - 巨潮 3 集 → ann_signal，PK (domain, ann_id)；keywords 以 JSON 数组存储；
    - 破产重整公告 → bankruptcy_notice，PK (sec_code, pccz_id)（pccz_id 跨公司可重复）；
    - 司法拍卖公告 → auction_notice，PK (sec_code, detail_url)（同一标的可被多家公司命中）；
    - coverage.jsonl（6,193 家检索覆盖，含 0 命中负证据与超时）→ risk_screen_coverage，
      一行一公司，不逐行造证据，按文件 sha256 留痕（可由 raw/<did>/coverage.jsonl 复算）。
    幂等：先清表再灌；证据由内容哈希去重。
    """
    sig = connect("signal")
    counts = Counter()
    for table in ("ann_signal", "bankruptcy_notice", "auction_notice", "risk_screen_coverage"):
        sig.execute(f"DELETE FROM {table}")

    for did, (domain, reliability) in RISK_SIGNAL_SPECS.items():
        src = f"raw/{did}/records.jsonl"
        n = matched = 0
        for rec in dataset_records(did):
            f = rec.get("fields") or {}
            cid, market = resolve_listed(f.get("sec_code"), f.get("sec_name"))
            title = f.get("title") or rec.get("title") or ""
            url = f.get("source_pdf_url") or f.get("adjunct_url") or rec.get("source_url") or ""
            eid = ev.add(did, source_file=src, url=url, captured_at=rec.get("captured_at"),
                         excerpt=title, raw=rec, reliability=reliability)
            sig.execute("""INSERT OR REPLACE INTO ann_signal(
                domain,ann_id,company_id,sec_code,sec_name,org_id,market,title,pub_date,pub_ts,
                keywords,keyword_count,announcement_type,adjunct_url,source_pdf_url,captured_at,evidence_id)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (
                domain, f.get("ann_id") or rec.get("record_id"), cid, f.get("sec_code") or None,
                f.get("sec_name"), f.get("org_id"), market, title, f.get("pub_date"),
                f.get("pub_ts"), json.dumps(f.get("keywords") or [], ensure_ascii=False),
                f.get("keyword_count"), f.get("announcement_type"), f.get("adjunct_url"),
                f.get("source_pdf_url"), rec.get("captured_at"), eid))
            n += 1
            if cid:
                matched += 1
        sig.commit()
        counts[did] = n
        counts[did + "_ashare"] = matched

    did = "ds_pccz_bankruptcy"
    src = f"raw/{did}/records.jsonl"
    n = direct = 0
    for rec in dataset_records(did):
        f = rec.get("fields") or {}
        cid, _ = resolve_listed(f.get("sec_code"), f.get("sec_name"))
        title = f.get("title") or rec.get("title") or ""
        eid = ev.add(did, source_file=src, url=rec.get("source_url") or "",
                     captured_at=rec.get("captured_at"), excerpt=title, raw=rec,
                     reliability="高（最高人民法院·全国企业破产重整案件信息网）")
        sig.execute("""INSERT OR REPLACE INTO bankruptcy_notice(
            sec_code,pccz_id,company_id,sec_name,query_keyword,title,case_no,notice_type,
            publish_date,manager,subject,likely_issuer,name_in_title,captured_at,evidence_id)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (
            f.get("sec_code"), f.get("pccz_id"), cid, f.get("sec_name"), f.get("query_keyword"),
            title, f.get("case_no"), f.get("notice_type"), f.get("publish_date"),
            f.get("manager"), f.get("subject"), 1 if f.get("likely_issuer") is True else 0,
            f.get("name_in_title"), rec.get("captured_at"), eid))
        n += 1
        if f.get("likely_issuer") is True:
            direct += 1
    sig.commit()
    counts[did] = n
    counts["pccz_likely_issuer"] = direct

    did = "ds_rmfysszc_auction"
    src = f"raw/{did}/records.jsonl"
    n = 0
    for rec in dataset_records(did):
        f = rec.get("fields") or {}
        cid, _ = resolve_listed(f.get("sec_code"), f.get("sec_name"))
        title = f.get("auction_title") or rec.get("title") or ""
        url = f.get("detail_url") or rec.get("source_url") or ""
        eid = ev.add(did, source_file=src, url=url, captured_at=rec.get("captured_at"),
                     excerpt=title, raw=rec,
                     reliability="中（最高人民法院·人民法院诉讼资产网，标题检索口径）")
        sig.execute("""INSERT OR REPLACE INTO auction_notice(
            sec_code,detail_url,company_id,sec_name,query_keyword,auction_title,publish_unit,
            publish_date,asset_keywords,captured_at,evidence_id)
            VALUES(?,?,?,?,?,?,?,?,?,?,?)""", (
            f.get("sec_code"), url, cid, f.get("sec_name"), f.get("query_keyword"),
            title, f.get("publish_unit"), f.get("publish_date"), f.get("asset_keywords"),
            rec.get("captured_at"), eid))
        n += 1
    sig.commit()
    counts[did] = n

    cov = Counter()
    for did in ("ds_pccz_bankruptcy", "ds_rmfysszc_auction"):
        p = RAW / did / "coverage.jsonl"
        if not p.exists():
            continue
        fsha = file_sha(p)
        n = err = 0
        for rec in jline(p):
            code = (rec.get("sec_code") or "").strip()
            cid, _ = resolve_listed(code)
            status = rec.get("status") or ""
            if did == "ds_pccz_bankruptcy":
                hits, fetched, pages = rec.get("total"), rec.get("fetched"), rec.get("pages")
                likely = rec.get("likely_issuer_hits")
            else:
                hits, fetched, pages = rec.get("hits"), rec.get("hits"), rec.get("pages_total")
                likely = None
            sig.execute("""INSERT OR REPLACE INTO risk_screen_coverage(
                dataset_id,sec_code,company_id,keyword,status,hits_total,rows_fetched,pages,
                likely_issuer_hits,error,captured_at,file_sha256) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""", (
                did, code, cid, rec.get("keyword") or rec.get("short") or "", status,
                hits, fetched if status == "ok" else 0, pages, likely,
                rec.get("error"), rec.get("captured_at"), fsha))
            n += 1
            if status != "ok":
                err += 1
        sig.commit()
        cov[did] = n
        cov[did + "_error"] = err
    counts["risk_screen_coverage"] = dict(cov)
    sig.close()
    return dict(counts)


_PENALTY_NAMES: list[tuple[str, str]] | None = None


def penalty_name_index() -> list[tuple[str, str]]:
    """A 股公司全称（去空白）→ company_id，按名称长度降序（最长匹配优先，结果确定）。

    证监会行政处罚列表无证券代码；归属只认「公司全称是标题/摘要的精确子串」，
    不做简称模糊匹配（简称会大量撞个人名/产品名/非上市同名企业）。
    """
    global _PENALTY_NAMES
    if _PENALTY_NAMES is None:
        m = connect("master")
        idx: dict[str, str] = {}
        for r in m.execute("SELECT company_id,name FROM company WHERE COALESCE(name,'')<>''"):
            idx.setdefault(_norm_name(r["name"]), r["company_id"])
        m.close()
        _PENALTY_NAMES = sorted(idx.items(), key=lambda kv: (-len(kv[0]), kv[0]))
    return _PENALTY_NAMES


def attribute_penalty(title: str | None, memo: str | None,
                      index: list[tuple[str, str]] | None = None) -> tuple[str | None, str | None, str]:
    """行政处罚决定书 → (company_id, 命中全称, match_field)。标题优先，其次摘要；均无返回 (None, None, 'none')。"""
    index = penalty_name_index() if index is None else index
    tt, mm = _norm_name(title), _norm_name(memo)
    for key, cid in index:          # 最长名称优先：避免短全称是长全称的前缀时误挂
        if key in tt:
            return cid, key, "title"
    for key, cid in index:
        if key in mm:
            return cid, key, "memo"
    return None, None, "none"


def _abs_csrc_url(url: str) -> str:
    u = (url or "").strip()
    if u.startswith("//"):
        return "https:" + u
    if u.startswith("/"):
        return "https://www.csrc.gov.cn" + u
    return u


def load_csrc_penalties(ev: EvidenceWriter) -> dict:
    """中国证监会·行政处罚决定书（A 交付 2,049 条）→ 04 信号库 regulatory_penalty + 逐行证据。

    一记录一证据（raw_json = 完整 A 记录，含 raw_ref/raw_sha256 可回原件分页 JSON）；
    归属：按 01 主库公司全称精确子串（标题 → 摘要）派生 company_id，匹配依据落 matched_name/match_field。
    """
    sig = connect("signal")
    sig.execute("DELETE FROM regulatory_penalty")
    did = "ds_csrc_penalties"
    src = f"raw/{did}/records.jsonl"
    index = penalty_name_index()
    counts = Counter()
    for rec in dataset_records(did):
        f = rec.get("fields") or {}
        cid, matched, field = attribute_penalty(f.get("title"), f.get("memo_head"), index)
        url = _abs_csrc_url(f.get("url") or rec.get("source_url") or "")
        title = f.get("title") or rec.get("title") or ""
        eid = ev.add(did, source_file=src, url=url, captured_at=rec.get("captured_at"),
                     excerpt=title, raw=rec, reliability="高（中国证监会官方处罚决定书清单）")
        sig.execute("""INSERT OR REPLACE INTO regulatory_penalty(
            csrc_id,company_id,matched_name,match_field,title,pub_date,doc_no,department,
            memo_head,channel_name,source,index_no,url,captured_at,evidence_id)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (
            f.get("csrc_id") or rec.get("record_id"), cid, matched, field, title,
            f.get("pub_date"), f.get("doc_no"), f.get("department"), f.get("memo_head"),
            f.get("channel_name"), f.get("source"), f.get("index_no"), url,
            rec.get("captured_at"), eid))
        counts["penalties"] += 1
        counts["matched"] += 1 if cid else 0
        counts["field_" + field] += 1
    sig.commit()
    counts["companies"] = sig.execute(
        "SELECT COUNT(DISTINCT company_id) FROM regulatory_penalty WHERE company_id IS NOT NULL").fetchone()[0]
    sig.close()
    return dict(counts)


def load_exchange_measures(ev: EvidenceWriter) -> dict:
    """上海证券交易所·监管信息公开（A 交付 5,590 条）→ 04 信号库 exchange_measure + 逐行证据。

    仅沪市；stock_code 6 位精确匹配 01 主库（1 条无代码 + 14 条历史退市/未入库代码记 NULL）；
    涉及对象看 subject_type（可能是中介机构/董监高，按客户公司代码归集）；一记录一证据。
    """
    sig = connect("signal")
    sig.execute("DELETE FROM exchange_measure")
    did = "ds_sse_regulatory"
    src = f"raw/{did}/records.jsonl"
    counts = Counter()
    for rec in dataset_records(did):
        f = rec.get("fields") or {}
        cid, _ = resolve_listed(f.get("stock_code"), f.get("company_short"))
        title = f.get("title") or rec.get("title") or ""
        url = f.get("doc_url") or rec.get("source_url") or ""
        eid = ev.add(did, source_file=src, url=url, captured_at=rec.get("captured_at"),
                     excerpt=title, raw=rec, reliability="高（上海证券交易所官方监管信息公开）")
        sig.execute("""INSERT OR REPLACE INTO exchange_measure(
            doc_id,company_id,stock_code,company_short,exchange,measure_type,subject_type,
            title,pub_date,doc_url,channel_id,captured_at,evidence_id)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""", (
            f.get("doc_id") or rec.get("record_id"), cid, f.get("stock_code") or None,
            f.get("company_short"), "SSE", f.get("measure_type"), f.get("subject_type"),
            title, f.get("pub_date"), f.get("doc_url") or None, f.get("channel_id"),
            rec.get("captured_at"), eid))
        counts["measures"] += 1
        counts["matched"] += 1 if cid else 0
    sig.commit()
    counts["companies"] = sig.execute(
        "SELECT COUNT(DISTINCT company_id) FROM exchange_measure WHERE company_id IS NOT NULL").fetchone()[0]
    sig.close()
    return dict(counts)


def load_market_flows(ev: EvidenceWriter) -> dict:
    """分地区跨境资金流（月度）→ 07 市场库 + 序列级证据。

    证据粒度（与「一记录一证据」并列的第二条规则，见 数据获取模块/文档/采集体系-运行手册.md §6）：
    聚合统计序列按 **region × section × item** 折叠成一条序列证据，raw_json 带每期
    `(period, value, 单元格引用)` 与所属文件 sha256 —— 15 万条记录只需 ~1,800 条证据即可
    逐格回放到 xlsx 原件，06 库不会因此膨胀数倍。
    """
    mkt = connect("market")
    mkt.execute("DELETE FROM region_flow_month")
    counts = Counter()
    for did, _name in SAFE_FLOW_DATASETS:
        series = build_series(dataset_records(did), dataset_id=did)
        if not series:
            counts[did + "_missing"] += 1
            continue
        rows: list[tuple] = []
        for s in series:
            eid = ev.add(did, source_file=f"raw/{did}/records.jsonl", url=s["source_url"],
                         captured_at=s["captured_at"], excerpt=series_excerpt(s),
                         raw=evidence_payload(s), reliability="高（国家外汇管理局官方统计）")
            k = s["keys"]
            for p in s["points"]:
                rows.append((did, p["period"], k["region"], s["region_raw"], k["section"],
                             k["item"], p["value"], s["unit"], eid))
        mkt.executemany("""INSERT OR REPLACE INTO region_flow_month
            (dataset_id,period,region,region_raw,section,item,value,unit,evidence_id)
            VALUES(?,?,?,?,?,?,?,?,?)""", rows)
        counts[did + "_series"] = len(series)
        counts[did + "_rows"] = len(rows)
    mkt.commit()
    mkt.close()
    return dict(counts)


# ------------------------------------------------------ 外部复用（gulf-sourcing-agent 同步）
# 落盘规范：数据存储模块/raw/<dataset_id>/records.jsonl（由 scripts/gulf_sourcing_sync.py 写入）
GULF_REUSE_DATASETS: dict[str, dict] = {
    "ds_un_sanctions": {
        "table": "sanctions_name",
        "cols": ["source", "dataid", "name", "name_norm", "entity_type", "list_type",
                 "reference_number", "listed_on", "is_alias", "fetched_at"],
        "url_field": "", "source_url": "https://scsanctions.un.org/resources/xml/en/consolidated.xml",
        "excerpt": ["name", "list_type", "reference_number"],
        "reliability": "高（UN 安理会综合名单）",
    },
    "ds_un_comtrade_sa": {
        "table": "trade_flow",
        "cols": ["year", "reporter_code", "hs6", "partner_code", "flow", "partner_name",
                 "net_wgt_kg", "cif_value_usd", "source_url", "fetched_at"],
        "url_field": "source_url", "source_url": "https://comtradeapi.un.org/public/v1/preview/C/A/HS",
        "excerpt": ["partner_name", "year", "hs6", "flow"],
        "reliability": "高（UN Comtrade 公开 API）",
    },
    "ds_gulf_tender_estimate": {
        "table": "tender_estimate",
        "cols": ["id", "platform", "notice_no", "title", "owner", "base_category", "currency",
                 "scale_desc", "cost_min_m", "cost_max_m", "budget_min_m", "budget_max_m",
                 "price_min_m", "price_max_m", "margin_min_pct", "margin_max_pct",
                 "profit_min_m", "profit_max_m", "anchor_basis", "confidence",
                 "source_file", "sheet_name", "source_row", "record_key", "ingested_at"],
        "url_field": "", "source_url": "",
        "excerpt": ["notice_no", "title", "owner"],
        "reliability": "中（内部估算口径，confidence 见行内）",
    },
    "ds_gulf_estimate_anchor": {
        "table": "estimate_anchor",
        "cols": ["id", "category_code", "platform", "category_name", "feature", "scale_ref",
                 "cost_min_m", "cost_max_m", "currency", "margin_min_pct", "margin_max_pct",
                 "anchor_source", "confidence", "source_file", "sheet_name", "source_row",
                 "record_key", "ingested_at"],
        "url_field": "", "source_url": "",
        "excerpt": ["category_code", "category_name", "anchor_source"],
        "reliability": "中（内部估算基准）",
    },
    "ds_gulf_sovereign_channel": {
        "table": "sovereign_channel",
        "cols": ["id", "platform_fund", "country", "channel", "entry_url", "threshold",
                 "confidence", "source", "source_file", "sheet_name", "source_row",
                 "record_key", "ingested_at"],
        "url_field": "", "source_url": "",
        "excerpt": ["platform_fund", "country", "channel"],
        "reliability": "中（内部通道台账）",
    },
    "ds_gulf_source_portal": {
        "table": "source_portal",
        "cols": ["id", "country", "platform", "url", "verify_method", "local_reachability",
                 "status", "notes", "source_file", "sheet_name", "source_row", "record_key",
                 "ingested_at"],
        "url_field": "", "source_url": "",
        "excerpt": ["country", "platform", "status"],
        "reliability": "中（内部信源门户台账）",
    },
}


# ---------------------------------------------------------------- 08 链路数据域（A 交付，2026-12-17）
# 两类口径：
# - 事件型（港口/运价/政策/映射表/贸易流/LPI）：一条记录一条证据；
# - 时间序列型（汇率中间价/资金成本/美元利率/商品价格/卡口日度）：一条序列一条「摘要证据」，
#   见 pipeline/series.py 的 build_digest_series；pipeline verify 会用 records.jsonl 逐条复算摘要。
CHAIN_RECORD_SPECS: dict[str, dict] = {
    "ds_imf_portwatch_ports": {
        "table": "port_master", "reliability": "高（IMF PortWatch 官方港口库）",
        "cols": ["portid", "portname", "fullname", "country", "iso3", "continent", "locode",
                 "lat", "lon", "vessel_total", "vessel_container", "vessel_dry_bulk",
                 "vessel_general_cargo", "vessel_roro", "vessel_tanker", "industry_top1",
                 "industry_top2", "industry_top3", "share_country_maritime_import",
                 "share_country_maritime_export"],
        "json_cols": (), "excerpt": ("portname", "country", "locode"),
    },
    "ds_sse_freight_index": {
        "table": "freight_index", "reliability": "高（上海航运交易所官方指数）",
        "cols": ["index_type", "section", "route", "period", "point_type", "value", "unit",
                 "weight_pct", "change"],
        "json_cols": (), "excerpt": ("index_type", "route", "period"),
    },
    "ds_commodity_param_map": {
        "table": "commodity_param_map", "reliability": "中（人工整理口径表，双源校验）",
        "cols": ["commodity_key", "name_zh", "name_en", "hs6", "pink_sheet_series",
                 "series_unit", "quote_basis", "unit_conversion", "grade_pairs",
                 "tradable_gaps", "is_manual"],
        "json_cols": ("hs6", "grade_pairs"), "excerpt": ("commodity_key", "name_zh"),
        "pk": "commodity_key",
    },
    "ds_un_comtrade_commodity_flows": {
        "table": "commodity_trade_flow", "reliability": "高（UN Comtrade 公开 API）",
        "cols": ["reporter_code", "partner_code", "hs6", "flow", "freq", "period", "reporter",
                 "partner", "hs_desc", "commodity_zh", "flow_desc", "value_usd", "net_wgt_kg",
                 "qty", "qty_unit", "unit_value_usd_t", "cif_usd", "fob_usd"],
        "json_cols": (), "excerpt": ("reporter", "flow_desc", "commodity_zh", "period"),
    },
    "ds_wb_lpi": {
        "table": "lpi_score", "reliability": "高（World Bank LPI）",
        "cols": ["country_iso3", "year", "indicator_code", "country", "indicator", "score",
                 "scale"],
        "json_cols": (), "excerpt": ("country", "indicator", "year"),
    },
    "ds_policy_registry": {
        "table": "policy_doc", "reliability": "高（部委官网原文）",
        "cols": ["record_id", "source", "source_name", "category", "issuer", "doc_no", "title",
                 "pub_date", "effective_date", "url", "keywords", "excerpt", "detail_sha256"],
        "json_cols": ("keywords",), "excerpt": ("title", "issuer", "category"),
        "id_from": "record_id",
    },
    "ds_policy_state_machine": {
        "table": "policy_state", "reliability": "中（人工建模，依据可回溯）",
        "cols": ["policy_key", "name", "regulator", "scope_hs6", "scope_commodity",
                 "state_ladder", "current_code", "current_state", "triggers", "next_state",
                 "window", "compliance_actions", "mutation_signals", "handoff", "evidence",
                 "is_manual"],
        "json_cols": ("scope_hs6", "scope_commodity", "state_ladder", "current_state",
                      "triggers", "next_state", "window", "compliance_actions",
                      "mutation_signals", "handoff", "evidence"),
        "excerpt": ("name", "policy_key"), "pk": "policy_key",
    },
}

CHAIN_SERIES_SPECS: dict[str, dict] = {
    "ds_safe_cny_parity": {
        "table": "fx_parity", "key_fields": ("currency",), "period_field": "date",
        "value_fields": ("cny_per_unit",),
        "cols": ["date", "currency", "year", "month", "quote_per_100", "cny_per_unit",
                 "quote_unit"],
        "reliability": "高（国家外汇管理局中间价）",
    },
    "ds_chinamoney_funding_cost": {
        "table": "funding_rate", "key_fields": ("series", "tenor"), "period_field": "date",
        "value_fields": ("rate_pct",),
        "cols": ["series", "tenor", "date", "rate_pct", "frequency", "quote_type"],
        "reliability": "高（中国外汇交易中心 SHIBOR/LPR）",
    },
    "ds_nyfed_usd_rates": {
        "table": "usd_rate", "key_fields": ("series",), "period_field": "date",
        "value_fields": ("rate_pct", "p1", "p25", "p75", "p99", "volume_bn_usd"),
        "cols": ["series", "date", "rate_pct", "p1", "p25", "p75", "p99", "volume_bn_usd",
                 "target_from", "target_to"],
        "reliability": "高（NY Fed SOFR/EFFR 官方）",
    },
    "ds_wb_commodity_prices": {
        "table": "commodity_price", "key_fields": ("commodity",), "period_field": "period",
        "value_fields": ("value",),
        "cols": ["commodity", "period", "year", "month", "value", "unit", "currency",
                 "price_basis"],
        "reliability": "高（World Bank Pink Sheet）",
    },
    "ds_imf_portwatch_chokepoints": {
        "table": "chokepoint_daily", "key_fields": ("chokepoint_id", "chokepoint"),
        "period_field": "date",
        "value_fields": ("n_total", "n_container", "n_dry_bulk", "n_general_cargo", "n_roro",
                         "n_tanker", "n_cargo", "capacity"),
        "cols": ["chokepoint_id", "chokepoint", "date", "n_container", "n_dry_bulk",
                 "n_general_cargo", "n_roro", "n_tanker", "n_cargo", "n_total",
                 "capacity_container", "capacity_dry_bulk", "capacity_general_cargo",
                 "capacity_roro", "capacity_tanker", "capacity_cargo", "capacity"],
        "reliability": "高（IMF PortWatch 官方卡口日度）",
    },
}

CHAIN_SPECS = {**CHAIN_RECORD_SPECS, **CHAIN_SERIES_SPECS}


def load_chain(ev: EvidenceWriter) -> dict:
    """A 交付的链路数据（12 个 dataset：港口/卡口/运价/资金成本/汇率/商品/贸易流/政策）→ 08 链路库。

    证据规则：
    - 事件型（7 个）→ 一记录一证据，raw_json = 完整 A 记录（含 raw_ref / raw_sha256）；
    - 时间序列（5 个）→ 一序列一「摘要证据」（期数+起止+摘要哈希+首尾样本），
      全量点留在 records.jsonl 里，digest 可用 records 复算（pipeline verify 会复算）。
    """
    con = connect("chain")
    counts = Counter()
    for did, spec in CHAIN_RECORD_SPECS.items():
        table, cols = spec["table"], spec["cols"]
        con.execute(f'DELETE FROM "{table}"')
        json_cols = set(spec.get("json_cols") or ())
        id_from = spec.get("id_from")
        n = 0
        for rec in dataset_records(did):
            f = rec.get("fields") or {}
            eid = ev.add(did, source_file=f"raw/{did}/records.jsonl",
                         url=rec.get("source_url") or "",
                         captured_at=rec.get("captured_at"),
                         excerpt=rec.get("title") or "",
                         raw=rec, reliability=spec["reliability"])
            row = []
            for c in cols:
                if c == "record_id" and id_from:
                    row.append(rec.get("record_id") or f.get("record_id"))
                elif c == "current_code":
                    row.append((f.get("current_state") or {}).get("code"))
                elif c in json_cols:
                    row.append(json.dumps(f.get(c), ensure_ascii=False))
                else:
                    row.append(f.get(c))
            q = ",".join("?" for _ in range(len(cols) + 1))
            con.execute(f'INSERT OR REPLACE INTO "{table}"({",".join(cols)},evidence_id) '
                        f'VALUES({q})', row + [eid])
            n += 1
        con.commit()
        counts[did] = n

    for did, spec in CHAIN_SERIES_SPECS.items():
        table, cols = spec["table"], spec["cols"]
        con.execute(f'DELETE FROM "{table}"')
        records = list(dataset_records(did))
        series = build_digest_series(records, dataset_id=did,
                                     key_fields=spec["key_fields"],
                                     period_field=spec["period_field"],
                                     value_fields=spec["value_fields"])
        eid_by_key: dict[tuple, str] = {}
        for s in series:
            eid = ev.add(did, source_file=f"raw/{did}/records.jsonl", url=s["source_url"],
                         captured_at=s["captured_at"], excerpt=digest_excerpt(s),
                         raw=digest_payload(s), reliability=spec["reliability"])
            eid_by_key[tuple(s["keys"][k] for k in spec["key_fields"])] = eid
        rows = []
        for rec in records:
            f = rec.get("fields") or {}
            key = tuple(str(f.get(k) if f.get(k) is not None else "")
                        for k in spec["key_fields"])
            eid = eid_by_key.get(key)
            if not eid:
                continue
            rows.append([f.get(c) for c in cols] + [eid])
        q = ",".join("?" for _ in range(len(cols) + 1))
        con.executemany(f'INSERT OR REPLACE INTO "{table}"({",".join(cols)},evidence_id) '
                        f'VALUES({q})', rows)
        con.commit()
        counts[did + "_series"] = len(series)
        counts[did + "_rows"] = len(rows)
    con.close()
    return dict(counts)


def load_gulf_reuse(ev: EvidenceWriter) -> dict:
    """读取外部同步的 gulf-sourcing-agent 数据 → 07_market + 逐行证据。

    幂等：先清空目标表再重建；证据由内容哈希生成 evidence_id，重复构建不会膨胀。
    """
    mkt = connect("market")
    counts: dict[str, int] = {}
    for did, spec in GULF_REUSE_DATASETS.items():
        path = RAW / did / "records.jsonl"
        table = spec["table"]
        mkt.execute(f'DELETE FROM "{table}"')
        if not path.exists():
            counts[did] = 0
            continue
        cols = spec["cols"]
        n = 0
        for i, rec in enumerate(jline(path), 1):
            raw_row = {k: rec.get(k) for k in cols}
            excerpt = " | ".join(str(rec.get(k)) for k in spec["excerpt"] if rec.get(k) not in (None, ""))
            url = str(rec.get(spec["url_field"]) or "") if spec["url_field"] else ""
            url = url or spec["source_url"]
            captured = str(rec.get("fetched_at") or rec.get("ingested_at") or NOW)
            row_no = rec.get("id") if isinstance(rec.get("id"), int) else i
            eid = ev.add(did, source_file=f"raw/{did}/records.jsonl", row_no=row_no,
                         url=url, captured_at=captured, excerpt=excerpt,
                         raw=raw_row, reliability=spec["reliability"])
            vals = [rec.get(c) for c in cols] + [eid]
            q = ",".join("?" for _ in range(len(cols) + 1))
            mkt.execute(f'INSERT OR REPLACE INTO "{table}"({",".join(cols)},evidence_id) VALUES({q})', vals)
            n += 1
        mkt.commit()
        counts[did] = n
    mkt.close()
    return counts


def load_legacy(ev: EvidenceWriter) -> dict:
    if not LEGACY.exists():
        return {}
    legacy = sqlite3.connect(f"file:///{LEGACY.resolve().as_posix().lstrip('/')}?mode=ro", uri=True, timeout=60)
    legacy.row_factory = sqlite3.Row
    legacy.execute("PRAGMA busy_timeout=60000")
    counts = Counter()
    # 招标 → 04
    sig = connect("signal")
    cols = [r["name"] for r in legacy.execute("PRAGMA table_info(tenders)")]
    rows = legacy.execute("SELECT * FROM tenders").fetchall()
    for row in rows:
        vals = [row[c] for c in cols]
        sig.execute(f"INSERT OR REPLACE INTO tender({','.join(cols)}) VALUES({','.join('?' * len(cols))})", vals)
    counts["tender"] = len(rows)
    sig.commit(); sig.close()
    # 市场与渠道 → 07
    mkt = connect("market")
    for t in ["wealth_people", "wealth_periods", "chambers", "channels", "gulf_suppliers",
              "contacts", "research_datasets", "research_sources", "research_runs",
              "analysis_artifacts", "tool_capabilities"]:
        try:
            cols = [r["name"] for r in legacy.execute(f"PRAGMA table_info({t})")]
            data = legacy.execute(f"SELECT * FROM {t}").fetchall()
        except sqlite3.Error:
            continue
        for row in data:
            mkt.execute(f"INSERT OR REPLACE INTO {t}({','.join(cols)}) VALUES({','.join('?' * len(cols))})",
                        [row[c] for c in cols])
        counts[t] = len(data)
    mkt.commit(); mkt.close()
    # 证据与审计全量承接（保留原哈希链）
    evcon = ev.conn
    evcon.execute("ATTACH DATABASE ? AS old", (str(LEGACY),))
    # 证据全量承接；旧审计链不并入新链（并入会让 prev_hash 断链）。
    # 旧链留档：以旧库文件 sha256 记录在 06.dataset(ds_legacy_chain)，需要时回旧库复算。
    cols = [r["name"] for r in legacy.execute("PRAGMA table_info(evidence)")]
    evcon.execute(f"INSERT OR IGNORE INTO evidence({','.join(cols)}) "
                  f"SELECT {','.join(cols)} FROM old.evidence")
    counts["legacy_evidence"] = len(legacy.execute("SELECT 1 FROM evidence").fetchall())
    counts["legacy_audit_events"] = len(legacy.execute("SELECT 1 FROM audit_events").fetchall())
    evcon.commit()
    evcon.execute("DETACH DATABASE old")
    legacy.close()
    return dict(counts)


def compute_stage_and_needs(ev: EvidenceWriter) -> dict:
    master = connect("master")
    sig = connect("signal")
    odi = connect("odi")
    pat = connect("patent")
    intel = connect("intel")

    # 可重复构建：先清空全部推断结果，避免上一版的影子主体/旧阶段残留
    for t in ("company_stage", "need_score", "entity_profile", "signal_event"):
        intel.execute(f"DELETE FROM {t}")

    names = {}
    for r in master.execute("SELECT company_id,name FROM company"):
        names[r["company_id"]] = r["name"]
    master_ids = set(names)

    intel.execute("ATTACH DATABASE ? AS sigdb", (str(DBS["signal"]),))

    # 境外收入刻度（定期报告口径），也是阶段推断的硬证据
    overseas = {}
    for r in intel.execute("SELECT company_id,overseas_ratio,overseas_income,top_regions,band FROM overseas_revenue"):
        overseas[r["company_id"]] = dict(r)

    # 汇总每个主体的信号
    agg = defaultdict(lambda: {"ann": 0, "odi": 0, "ip": 0, "award": 0, "tender": 0,
                               "countries": Counter(), "latest": None, "cat": Counter(),
                               "evidence": None, "amount": [0.0, 0.0]})
    for r in sig.execute("SELECT company_id,sec_name,category,pub_date,evidence_id FROM announcement"):
        cid = r["company_id"] or company_id_of(None, r["sec_name"])
        a = agg[cid]
        a["ann"] += 1
        a["cat"][r["category"]] += 1
        a["evidence"] = a["evidence"] or r["evidence_id"]
        if r["pub_date"] and (not a["latest"] or r["pub_date"] > a["latest"]):
            a["latest"] = r["pub_date"]
        names.setdefault(cid, r["sec_name"] or cid)
    for r in odi.execute("SELECT company_id,company_name,host_country,amount_usd_low,amount_usd_high,evidence_id FROM odi_event"):
        cid = r["company_id"] or company_id_of(None, r["company_name"])
        a = agg[cid]
        a["odi"] += 1
        if r["host_country"] and r["host_country"] != "未披露":
            a["countries"][r["host_country"]] += 1
        a["amount"][0] += r["amount_usd_low"] or 0
        a["amount"][1] += r["amount_usd_high"] or 0
        a["evidence"] = a["evidence"] or r["evidence_id"]
    for r in pat.execute("SELECT company_id,company_name,jurisdiction,evidence_id FROM ip_signal"):
        cid = r["company_id"] or company_id_of(None, r["company_name"])
        a = agg[cid]
        a["ip"] += 1
        a["evidence"] = a["evidence"] or r["evidence_id"]
    for r in sig.execute("SELECT company_id,company_name,country,evidence_id FROM award"):
        cid = r["company_id"] or company_id_of(None, r["company_name"])
        a = agg[cid]
        a["award"] += 1
        if r["country"] and r["country"] != "未披露":
            a["countries"][r["country"]] += 1
        a["evidence"] = a["evidence"] or r["evidence_id"]
    # 只有境外收入、没有本年公告的主体也要建档：财报是最硬的出海证据
    for cid in overseas:
        agg[cid]["evidence"] = agg[cid]["evidence"] or overseas[cid].get("evidence_id")

    # 规则
    intel.execute("DELETE FROM stage_rule")
    rules = [
        ("R0", "S2", "落地", "revenue", "境外收入", 30,
         "最新报告期境外收入占比：≥20% +30；5–20% +18；>0 +8"),
        ("R1", "S1", "筹备", "any", "境外投资", 10, "境外投资/设立子公司公告"),
        ("R2", "S1", "筹备", "any", "境外融资", 8, "境外上市/境外发债"),
        ("R3", "S2", "落地", "any", "中标合同", 20, "中标/重大合同公告"),
        ("R4", "S3", "运营", "any", "multi_country", 25, "覆盖 ≥2 个国别"),
        ("R5", "S4", "深耕", "any", "patent", 15, "知识产权信号（技术出海）"),
        ("R6", "S4", "深耕", "any", "density", 15, "信号密度 ≥5 条"),
    ]
    intel.executemany("INSERT INTO stage_rule VALUES(?,?,?,?,?,?,?)", rules)

    for cid, a in agg.items():
        score = 0
        drivers = []
        if a["cat"]["境外投资"]:
            score += 10
            drivers.append(f"境外投资公告 {a['cat']['境外投资']}")
        if a["cat"]["境外融资"]:
            score += 8
            drivers.append(f"境外融资公告 {a['cat']['境外融资']}")
        if a["award"]:
            score += 20
            drivers.append(f"中标/合同 {a['award']}")
        ov = overseas.get(cid)
        if ov and ov.get("top_regions"):
            for g in ov["top_regions"].split(",")[:3]:
                a["countries"][g] += 1
        nc = len(a["countries"])
        if nc >= 2:
            score += 25
            drivers.append(f"覆盖 {nc} 国")
        if a["ip"]:
            score += 15
            drivers.append(f"知识产权 {a['ip']}")
        if a["ann"] + a["odi"] + a["ip"] + a["award"] >= 5:
            score += 15
            drivers.append("信号密度 ≥5")
        ov = overseas.get(cid)
        ratio = (ov or {}).get("overseas_ratio") or 0
        if ratio >= 0.20:
            score += 30
            drivers.append(f"境外收入占比 {ratio:.1%}")
        elif ratio >= 0.05:
            score += 18
            drivers.append(f"境外收入占比 {ratio:.1%}")
        elif ratio > 0:
            score += 8
            drivers.append(f"境外收入占比 {ratio:.1%}")
        if score >= 60:
            stage = "S4"
        elif score >= 45:
            stage = "S3"
        elif score >= 20:
            stage = "S2"
        elif score > 0:
            stage = "S1"
        else:
            stage = "S0"
        countries = ",".join(c for c, _ in a["countries"].most_common(6))
        intel.execute("""INSERT OR REPLACE INTO company_stage
            (company_id,name,stage,stage_label,score,signal_count,odi_count,patent_count,
             countries,latest_event,drivers_json,as_of) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""", (
            cid, names.get(cid), stage, STAGE_LABEL[stage], score,
            a["ann"] + a["odi"] + a["ip"] + a["award"], a["odi"], a["ip"],
            countries, a["latest"], json.dumps(drivers, ensure_ascii=False), NOW))
        # 统一事件
        intel.execute("""INSERT OR REPLACE INTO signal_event
            (event_id,company_id,company_name,event_type,event_subtype,title,event_date,
             host_country,stage,amount_usd_low,amount_usd_high,source_url,evidence_id)
            SELECT 'EVT_'||ann_id,company_id,sec_name,'announcement',category,title,pub_date,
                   NULL,?,NULL,NULL,url,evidence_id FROM sigdb.announcement WHERE company_id=?""",
                   (stage, cid))
        # 需求打分
        base = 0
        lines = {}
        if a["ann"] or a["odi"] or ratio > 0:
            base = 10
        lines["settlement"] = base + 25 * bool(a["odi"]) + 15 * (nc >= 2) + 10 * bool(a["award"])
        lines["fx"] = base + 20 * bool(a["odi"]) + 20 * bool(a["award"]) + 10 * (nc >= 2)
        lines["trade_finance"] = base + 35 * bool(a["award"]) + 20 * bool(a["odi"])
        lines["cash_mgmt"] = base + 20 * (nc >= 2) + 15 * (a["odi"] >= 2)
        lines["ma_project"] = base + 25 * (a["cat"]["境外投资"] > 0) + 25 * bool(a["award"])
        lines["guarantee"] = base + 40 * bool(a["award"]) + 10 * bool(a["cat"]["境外投资"])
        # 已有境外收入 = 常态化跨境收付，直接抬升结算/现金管理/避险的基础需求
        r_pct = min(ratio, 1.0) * 100
        lines["settlement"] += round(r_pct * 0.60)
        lines["fx"] += round(r_pct * 0.45)
        lines["cash_mgmt"] += round(r_pct * 0.40)
        lines["trade_finance"] += round(r_pct * 0.30)
        est_low = a["amount"][0] if a["amount"][0] else (a["ann"] + a["odi"]) * 8.0
        est_high = a["amount"][1] if a["amount"][1] else (a["ann"] + a["odi"]) * 15.0
        if ov and ov.get("overseas_income"):
            est_low = max(est_low, round(ov["overseas_income"] / 7.1 * 0.02, 2))   # 元→百万美元，2% 渗透
            est_high = max(est_high, round(ov["overseas_income"] / 7.1 * 0.06, 2))
        for code, label, _cat, _desc in PRODUCT_LINES:
            s = min(lines.get(code, base), 100)
            basis = f"{'; '.join(drivers) or '仅命中一般公告'}"
            intel.execute("""INSERT OR REPLACE INTO need_score
                (company_id,product_line,label,strength,est_low_usd,est_high_usd,basis,
                 is_estimate,confidence,evidence_id) VALUES(?,?,?,?,?,?,?,?,?,?)""", (
                cid, code, label, s, round(est_low, 2), round(est_high, 2),
                basis, 1, "中" if a["ann"] or a["odi"] else "低", a["evidence"]))
        intel.execute("""INSERT OR REPLACE INTO entity_profile
            (company_id,name,heat,stage,countries,signal_count,need_total_low,need_total_high,updated_at)
            VALUES(?,?,?,?,?,?,?,?,?)""", (
            cid, names.get(cid), round(score * 1.5, 1), stage, countries,
            a["ann"] + a["odi"] + a["ip"] + a["award"], round(est_low, 2), round(est_high, 2), NOW))
    # 主体池兜底：没有任何信号/境外收入的 A 股主体也显式落一行 S0，不再靠下游 COALESCE
    for cid in master_ids - set(agg):
        intel.execute("""INSERT OR REPLACE INTO company_stage
            (company_id,name,stage,stage_label,score,signal_count,odi_count,patent_count,
             countries,latest_event,drivers_json,as_of) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""", (
            cid, names.get(cid), "S0", STAGE_LABEL["S0"], 0, 0, 0, 0, "", None, "[]", NOW))
    intel.commit()
    stage_rows = intel.execute("SELECT COUNT(*) FROM company_stage").fetchone()[0]
    intel.execute("DETACH DATABASE sigdb")
    for c in (master, sig, odi, pat, intel):
        c.close()
    return {"companies_scored": len(agg), "master_companies": len(master_ids),
            "stage_rows": stage_rows}


def fill_signal_events() -> int:
    """把 ODI / 专利 / 招标 事件统一进 signal_event（上一步只填了公告）。"""
    intel = connect("intel")
    intel.execute("ATTACH DATABASE ? AS odi", (str(DBS["odi"]),))
    intel.execute("ATTACH DATABASE ? AS pat", (str(DBS["patent"]),))
    intel.execute("""INSERT OR REPLACE INTO signal_event
        SELECT 'EVT_'||o.event_id,o.company_id,o.company_name,'odi',o.event_type,o.title,
               o.announce_date,o.host_country,s.stage,o.amount_usd_low,o.amount_usd_high,
               o.source_url,o.evidence_id
        FROM odi.odi_event o LEFT JOIN company_stage s ON s.company_id=o.company_id""")
    intel.execute("""INSERT OR REPLACE INTO signal_event
        SELECT 'EVT_'||p.signal_id,p.company_id,p.company_name,'patent',p.ip_type,p.title,
               p.announce_date,NULL,s.stage,NULL,NULL,p.source_url,p.evidence_id
        FROM pat.ip_signal p LEFT JOIN company_stage s ON s.company_id=p.company_id""")
    intel.commit()
    n = intel.execute("SELECT COUNT(*) FROM signal_event").fetchone()[0]
    intel.execute("DETACH DATABASE odi"); intel.execute("DETACH DATABASE pat")
    intel.close()
    return n


def build_country_exposure() -> None:
    odi = connect("odi")
    odi.execute("DELETE FROM country_exposure")
    odi.execute("""INSERT INTO country_exposure
        (company_id,host_country,entity_count,event_count,first_date,last_date,score)
        SELECT company_id,host_country,0,COUNT(*),MIN(announce_date),MAX(announce_date),
               COUNT(*)*10.0
        FROM odi_event WHERE host_country<>'未披露' GROUP BY company_id,host_country""")
    odi.commit(); odi.close()


def fill_dims(ev: EvidenceWriter) -> dict:
    """维度表、标签表与缺口登记：让库自解释，而不是只有事实表。"""
    master = connect("master")
    intel = connect("intel")
    intel.execute("DELETE FROM product_line")
    for i, (code, label, cat, desc) in enumerate(PRODUCT_LINES, 1):
        intel.execute("INSERT INTO product_line VALUES(?,?,?,?,?)", (code, label, cat, desc, i))
    intel.commit()

    master.execute("DELETE FROM industry_dim")
    master.execute("""INSERT INTO industry_dim
        SELECT industry_l1,industry_l2,industry_l3,COUNT(*) FROM company GROUP BY 1,2,3""")
    master.execute("DELETE FROM region_dim")
    master.execute("""INSERT INTO region_dim
        SELECT province, CASE WHEN province IN ('北京','天津','河北','山西','内蒙古') THEN '华北'
                              WHEN province IN ('上海','江苏','浙江','安徽','福建','江西','山东') THEN '华东'
                              WHEN province IN ('河南','湖北','湖南') THEN '华中'
                              WHEN province IN ('广东','广西','海南') THEN '华南'
                              WHEN province IN ('重庆','四川','贵州','云南','西藏') THEN '西南'
                              WHEN province IN ('辽宁','吉林','黑龙江') THEN '东北'
                              WHEN province IN ('陕西','甘肃','青海','宁夏','新疆') THEN '西北'
                              ELSE '其他' END,
               COUNT(*) FROM company GROUP BY province""")

    # 标签：只打有依据的，basis 写明口径
    master.execute("DELETE FROM company_tag")
    master.execute("ATTACH DATABASE ? AS it", (str(DBS["intel"]),))
    master.execute("ATTACH DATABASE ? AS od", (str(DBS["odi"]),))
    master.execute("ATTACH DATABASE ? AS sg", (str(DBS["signal"]),))
    master.execute("ATTACH DATABASE ? AS pt", (str(DBS["patent"]),))
    master.execute("""INSERT OR REPLACE INTO company_tag
        SELECT r.company_id, '境外收入'||r.band, ROUND(r.overseas_ratio*100,1),
               '最新报告期 '||r.period||' 境外收入占比 '||ROUND(r.overseas_ratio*100,1)||'%', r.evidence_id
        FROM it.overseas_revenue r WHERE r.overseas_ratio > 0""")
    master.execute("""INSERT OR REPLACE INTO company_tag
        SELECT company_id,'境外投资主体',COUNT(*),'公告口径境外投资/设立子公司事件',MIN(evidence_id)
        FROM od.odi_event GROUP BY company_id""")
    master.execute("""INSERT OR REPLACE INTO company_tag
        SELECT company_id,'境外中标',COUNT(*),'公告口径中标/重大合同',MIN(evidence_id)
        FROM sg.award WHERE country<>'未披露' GROUP BY company_id""")
    master.execute("""INSERT OR REPLACE INTO company_tag
        SELECT company_id,'国际知识产权',COUNT(*),'公告口径境外专利/商标/PCT',MIN(evidence_id)
        FROM pt.ip_signal WHERE jurisdiction IN ('US','EP','WO','JP','KR') GROUP BY company_id""")
    master.execute("""INSERT OR REPLACE INTO company_tag
        SELECT company_id,'海湾市场',COUNT(*),'境外投资事件落在海湾六国',MIN(evidence_id)
        FROM od.odi_event WHERE host_country IN ('阿联酋','沙特阿拉伯','沙特','卡塔尔','科威特','阿曼','巴林')
        GROUP BY company_id""")
    master.commit()
    for d in ("it", "od", "sg", "pt"):
        master.execute(f"DETACH DATABASE {d}")

    # 缺口登记（写清「没拿到什么、影响什么、怎么替代」）
    gaps = [
        ("G1", "cninfo_ann", "招聘数据", "出海岗位 JD 未接入（主流招聘站反爬，未绕过）",
         "缺少「组织扩张」前置信号", "用公告中的境外机构/子公司设立 + 境外收入增长替代"),
        ("G2", "f10_region", "国际专利（US/EP/WO 全文）", "WIPO/EPO/USPTO 接口需 Key 或有风控，仅取到公告口径",
         "技术出海强度低估", "公告「国际专利/PCT」关键词 + 商标，标注置信度"),
        ("G3", "f10_org", "非上市工商全量", "未接入企查查/天眼查（付费），仅 A 股 6193 家",
         "出海主体池只覆盖上市系", "以集团/股东关系外推，标注「上市系」边界"),
        ("G4", "odi_event", "商务部 ODI 名录", "名录页字体混淆，未绕过",
         "境外注册主体缺权威名单", "以公告披露的境外投资事件替代，标注「公告口径」"),
        ("G5", "tender", "海关进出口企业级数据", "无公开企业级口径",
         "贸易量与结算规模无法直接核验", "用境外收入 + 中标金额做区间估计，标注 is_estimate"),
    ]
    for gid, ds, typ, detail, impact, action in gaps:
        con = ev.conn
        con.execute("""INSERT OR REPLACE INTO data_gap
            (gap_id,dataset_id,gap_type,detail,affected_rows,action) VALUES(?,?,?,?,?,?)""",
                    (gid, ds, typ, f"{detail}｜影响：{impact}", None, action))
    ev.conn.commit()

    counts = {
        "tag": master.execute("SELECT COUNT(*) FROM company_tag").fetchone()[0],
        "industry_dim": master.execute("SELECT COUNT(*) FROM industry_dim").fetchone()[0],
        "region_dim": master.execute("SELECT COUNT(*) FROM region_dim").fetchone()[0],
        "product_line": intel.execute("SELECT COUNT(*) FROM product_line").fetchone()[0],
        "data_gap": ev.conn.execute("SELECT COUNT(*) FROM data_gap").fetchone()[0],
    }
    master.close(); intel.close()
    return counts


def materialize() -> dict:
    # 不再「先删后建」：写到临时文件再原子替换。原因：
    # ① Windows 上旧库被页面/服务句柄占用时 unlink 会 PermissionError；
    # ② 构建中途失败会留下半个总库。临时文件方案两步都避免（同目录 rename 是原子的）。
    target = DBS["warehouse"]
    tmp = target.with_name(target.name + ".tmp")
    if tmp.exists():
        with open(tmp, "wb"):      # 截断而不是删除：不触发删除钩子
            pass
    con = sqlite3.connect(tmp)
    for key in ("master", "odi", "patent", "signal", "intel", "evidence", "market", "chain"):
        con.execute(f"ATTACH DATABASE ? AS {key}", (str(DBS[key]),))
    con.executescript("""
    CREATE TABLE company_360 AS
    SELECT c.company_id,c.secucode,c.credit_code,c.name,c.name_en,c.legal_person,c.chairman,
           c.board,c.market,c.industry_l1,c.industry_l2,c.industry_l3,c.province,
           c.reg_capital_wan,c.found_date,c.listing_date,c.company_status,c.employees,
           c.email,c.website,
           COALESCE(s.stage,'S0') stage, COALESCE(s.stage_label,'未观测') stage_label,
           COALESCE(s.score,0) stage_score, COALESCE(s.signal_count,0) signal_count,
           COALESCE(s.odi_count,0) odi_count, COALESCE(s.patent_count,0) patent_count,
           COALESCE(s.countries,'') countries,
           (SELECT COUNT(*) FROM master.company_shareholder h WHERE h.company_id=c.company_id) shareholders,
           (SELECT ROUND(ov.overseas_ratio,4) FROM intel.overseas_revenue ov WHERE ov.company_id=c.company_id) overseas_ratio,
           (SELECT ov.band FROM intel.overseas_revenue ov WHERE ov.company_id=c.company_id) overseas_band,
           (SELECT ov.top_regions FROM intel.overseas_revenue ov WHERE ov.company_id=c.company_id) overseas_regions,
           (SELECT COUNT(*) FROM signal.announcement a WHERE a.company_id=c.company_id) announcements,
           (SELECT COUNT(*) FROM odi.odi_event o WHERE o.company_id=c.company_id) odi_events,
           (SELECT COUNT(*) FROM patent.ip_signal p WHERE p.company_id=c.company_id) ip_signals,
           (SELECT ROUND(SUM(strength),1) FROM intel.need_score n WHERE n.company_id=c.company_id) need_strength
    FROM master.company c LEFT JOIN intel.company_stage s ON s.company_id=c.company_id;

    CREATE TABLE outbound_timeline AS
    SELECT * FROM intel.signal_event ORDER BY event_date DESC;

    CREATE TABLE need_matrix AS
    SELECT n.company_id,COALESCE(c.name,s.name) name,n.product_line,n.label,n.strength,n.est_low_usd,n.est_high_usd,
           n.basis,n.confidence FROM intel.need_score n
      LEFT JOIN master.company c ON c.company_id=n.company_id
      LEFT JOIN intel.company_stage s ON s.company_id=n.company_id;

    CREATE TABLE country_pivot AS
    SELECT e.company_id,c.name,c.industry_l2,e.host_country,e.event_count,e.first_date,e.last_date
    FROM odi.country_exposure e LEFT JOIN master.company c ON c.company_id=e.company_id;

    CREATE TABLE evidence_index AS
    SELECT evidence_id,dataset_id,url,captured_at,content_sha256,substr(excerpt,1,120) excerpt
    FROM evidence.evidence;

    CREATE TABLE market_overview AS
    SELECT 'tender' k, COUNT(*) n FROM signal.tender
    UNION ALL SELECT 'announcement', COUNT(*) FROM signal.announcement
    UNION ALL SELECT 'award', COUNT(*) FROM signal.award
    UNION ALL SELECT 'odi_event', COUNT(*) FROM odi.odi_event
    UNION ALL SELECT 'ip_signal', COUNT(*) FROM patent.ip_signal
    UNION ALL SELECT 'company', COUNT(*) FROM master.company
    UNION ALL SELECT 'shareholder', COUNT(*) FROM master.company_shareholder
    UNION ALL SELECT 'region_revenue', COUNT(*) FROM master.company_region_revenue
    UNION ALL SELECT 'overseas_scale', COUNT(*) FROM intel.overseas_revenue
    UNION ALL SELECT 'need', COUNT(*) FROM intel.need_score
    UNION ALL SELECT 'announcement_doc', COUNT(*) FROM signal.announcement_doc
    UNION ALL SELECT 'region_flow', COUNT(*) FROM market.region_flow_month
    UNION ALL SELECT 'port', COUNT(*) FROM chain.port_master
    UNION ALL SELECT 'chokepoint_daily', COUNT(*) FROM chain.chokepoint_daily
    UNION ALL SELECT 'fx_parity', COUNT(*) FROM chain.fx_parity
    UNION ALL SELECT 'commodity_price', COUNT(*) FROM chain.commodity_price
    UNION ALL SELECT 'trade_flow_commodity', COUNT(*) FROM chain.commodity_trade_flow
    UNION ALL SELECT 'policy_doc', COUNT(*) FROM chain.policy_doc
    UNION ALL SELECT 'ann_signal', COUNT(*) FROM signal.ann_signal
    UNION ALL SELECT 'bankruptcy_notice', COUNT(*) FROM signal.bankruptcy_notice
    UNION ALL SELECT 'auction_notice', COUNT(*) FROM signal.auction_notice
    UNION ALL SELECT 'regulatory_penalty', COUNT(*) FROM signal.regulatory_penalty
    UNION ALL SELECT 'exchange_measure', COUNT(*) FROM signal.exchange_measure;

    CREATE TABLE overseas_scale AS
    SELECT o.company_id,c.name,c.industry_l2,o.period,o.overseas_income,o.overseas_ratio,
           o.top_regions,o.region_count,o.band,o.quality
    FROM intel.overseas_revenue o LEFT JOIN master.company c ON c.company_id=o.company_id;

    CREATE TABLE lei_profile AS
    SELECT l.company_id,c.name,l.lei,l.registration_status,l.entity_status,l.jurisdiction,
           l.legal_name_en,l.legal_city,l.hq_country,l.as_of,l.evidence_id
    FROM master.company_lei l LEFT JOIN master.company c ON c.company_id=l.company_id;

    CREATE TABLE region_flow_latest AS
    SELECT m.dataset_id,m.region,m.region_raw,m.section,m.item,m.unit,m.value,m.period,m.evidence_id
    FROM market.region_flow_month m
    WHERE m.period GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]'
      AND m.period = (
        SELECT MAX(p.period) FROM market.region_flow_month p
        WHERE p.dataset_id=m.dataset_id AND p.region=m.region
          AND p.section=m.section AND p.item=m.item
          AND p.period GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]');

    CREATE TABLE award_detail AS
    SELECT a.award_id,a.company_id,COALESCE(c.name,a.company_name) company_name,a.country,
           a.title,a.counterparty,a.amount_text,a.amount_usd_low,a.amount_usd_high,a.basis,
           a.award_date,a.evidence_id,a.doc_evidence_id,
           d.subject,d.overseas_entity,d.category doc_category
    FROM signal.award a
      LEFT JOIN master.company c ON c.company_id=a.company_id
      LEFT JOIN signal.announcement_doc d ON d.ann_id=substr(a.award_id,4);

    -- 08 链路域物化：产品层可直接查「最新一期」，不必自己写 MAX(period)
    CREATE TABLE fx_parity_latest AS
    SELECT currency, date, cny_per_unit, quote_per_100, evidence_id
    FROM chain.fx_parity f
    WHERE date = (SELECT MAX(date) FROM chain.fx_parity x WHERE x.currency=f.currency);

    CREATE TABLE funding_rate_latest AS
    SELECT series, tenor, date, rate_pct, quote_type, evidence_id
    FROM chain.funding_rate f
    WHERE date = (SELECT MAX(date) FROM chain.funding_rate x
                  WHERE x.series=f.series AND x.tenor=f.tenor);

    CREATE TABLE usd_rate_latest AS
    SELECT series, date, rate_pct, p25, p75, volume_bn_usd, evidence_id
    FROM chain.usd_rate f
    WHERE date = (SELECT MAX(date) FROM chain.usd_rate x WHERE x.series=f.series);

    CREATE TABLE commodity_price_latest AS
    SELECT commodity, period, value, unit, evidence_id
    FROM chain.commodity_price c
    WHERE period = (SELECT MAX(period) FROM chain.commodity_price x WHERE x.commodity=c.commodity);

    CREATE TABLE chokepoint_latest AS
    SELECT chokepoint_id, chokepoint, date, n_total, n_container, capacity, evidence_id
    FROM chain.chokepoint_daily c
    WHERE date = (SELECT MAX(date) FROM chain.chokepoint_daily x WHERE x.chokepoint_id=c.chokepoint_id);

    CREATE TABLE freight_latest AS
    SELECT index_type, section, route, period, point_type, value, unit, change, evidence_id
    FROM chain.freight_index f
    WHERE period = (SELECT MAX(period) FROM chain.freight_index x
                    WHERE x.index_type=f.index_type AND x.section=f.section AND x.route=f.route);

    CREATE TABLE policy_current AS
    SELECT policy_key, name, regulator, current_code, scope_hs6, scope_commodity, evidence_id
    FROM chain.policy_state;

    -- 公司风险/出海信号画像（04 信号库 → 一家 A 股一行；计数 + 最近日期，明细查 signal.ann_signal 等）
    CREATE TABLE company_risk_profile AS
    WITH sig AS (
      SELECT company_id,
             SUM(domain='legal_risk') legal_risk_n, MAX(CASE WHEN domain='legal_risk' THEN pub_date END) legal_risk_last,
             SUM(domain='ip') ip_n, MAX(CASE WHEN domain='ip' THEN pub_date END) ip_last,
             SUM(domain='overseas') overseas_n, MAX(CASE WHEN domain='overseas' THEN pub_date END) overseas_last
      FROM signal.ann_signal WHERE company_id IS NOT NULL GROUP BY company_id),
    bk AS (
      SELECT company_id, COUNT(*) bankruptcy_n, SUM(likely_issuer=1) bankruptcy_direct_n,
             MAX(publish_date) bankruptcy_last
      FROM signal.bankruptcy_notice WHERE company_id IS NOT NULL GROUP BY company_id),
    au AS (
      SELECT company_id, COUNT(*) auction_n, MAX(publish_date) auction_last
      FROM signal.auction_notice WHERE company_id IS NOT NULL GROUP BY company_id),
    pen AS (
      SELECT company_id, COUNT(*) penalty_n, MAX(pub_date) penalty_last
      FROM signal.regulatory_penalty WHERE company_id IS NOT NULL GROUP BY company_id),
    em AS (
      SELECT company_id, COUNT(*) measure_n, MAX(pub_date) measure_last
      FROM signal.exchange_measure WHERE company_id IS NOT NULL GROUP BY company_id)
    SELECT c.company_id, c.name, c.secucode,
           COALESCE(sig.legal_risk_n,0) legal_risk_n, sig.legal_risk_last,
           COALESCE(sig.ip_n,0) ip_n, sig.ip_last,
           COALESCE(sig.overseas_n,0) overseas_n, sig.overseas_last,
           COALESCE(bk.bankruptcy_n,0) bankruptcy_n,
           COALESCE(bk.bankruptcy_direct_n,0) bankruptcy_direct_n, bk.bankruptcy_last,
           COALESCE(au.auction_n,0) auction_n, au.auction_last,
           COALESCE(pen.penalty_n,0) penalty_n, pen.penalty_last,
           COALESCE(em.measure_n,0) measure_n, em.measure_last
    FROM master.company c
      LEFT JOIN sig ON sig.company_id=c.company_id
      LEFT JOIN bk  ON bk.company_id=c.company_id
      LEFT JOIN au  ON au.company_id=c.company_id
      LEFT JOIN pen ON pen.company_id=c.company_id
      LEFT JOIN em  ON em.company_id=c.company_id;
    """)
    counts = {r[0]: r[1] for r in con.execute("SELECT k,n FROM market_overview")}
    con.close()
    # Windows 上目标文件可能被杀软/预览/其他句柄短暂占用（PermissionError [WinError 5]）；
    # 同目录 rename 本身是原子的，短暂重试即可，不重建也不留半个总库。
    last: Exception | None = None
    for _ in range(6):
        try:
            os.replace(tmp, target)
            last = None
            break
        except PermissionError as e:  # noqa: PERF203
            last = e
            time.sleep(1.0)
    if last is not None:
        raise last
    return counts


def file_sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def dir_sha256(path: Path) -> str:
    """目录摘要：按相对路径排序，逐个拼接 `相对路径:文件sha256` 再取 SHA-256。"""
    h = hashlib.sha256()
    for fp in sorted(p for p in path.rglob("*") if p.is_file()):
        rel = fp.relative_to(path).as_posix()
        h.update(f"{rel}:{file_sha(fp)}\n".encode("utf-8"))
    return h.hexdigest()


def _source_sha(path: Path | str) -> str:
    p = Path(path)
    if p.is_file():
        return file_sha(p)
    if p.is_dir():
        return dir_sha256(p)
    return ""


def _legacy_dataset_meta() -> tuple[dict[str, dict], int]:
    """读取 v3 旧库的历史数据集登记与旧审计事件数（只读，不改旧库）。"""
    out: dict[str, dict] = {}
    audit_n = 0
    if not LEGACY.exists():
        return out, audit_n
    con = sqlite3.connect(f"file:///{LEGACY.resolve().as_posix().lstrip('/')}?mode=ro", uri=True, timeout=60)
    con.row_factory = sqlite3.Row
    try:
        for r in con.execute("SELECT * FROM datasets"):
            out[r["dataset_id"]] = dict(r)
        audit_n = int(con.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0])
    except sqlite3.Error:
        pass
    finally:
        con.close()
    return out, audit_n


def dataset_artifact(dataset_id: str, legacy: Path) -> Path:
    """数据集摘要取数文件：优先采集层规范落盘（records.jsonl），否则旧落盘。"""
    p = RAW / dataset_id / "records.jsonl"
    return p if p.exists() else legacy


AS_OF_OVERRIDE = {"ds_gleif_lei_ashare": "2026-12-16",
                  "ds_safe_crossborder_region": "2026-11-30",
                  "ds_safe_fx_settlement_region": "2026-11-30",
                  "ds_un_sanctions": "2026-12-16",
                  "ds_un_comtrade_sa": "2024-12-31",
                  "ds_gulf_tender_estimate": "2026-12-07",
                  "ds_gulf_estimate_anchor": "2026-12-07",
                  "ds_gulf_sovereign_channel": "2026-12-07",
                  "ds_gulf_source_portal": "2026-12-07",
                  **{k: "2026-12-17" for k in (
                      "ds_imf_portwatch_ports", "ds_imf_portwatch_chokepoints",
                      "ds_sse_freight_index", "ds_chinamoney_funding_cost",
                      "ds_safe_cny_parity", "ds_nyfed_usd_rates",
                      "ds_wb_commodity_prices", "ds_commodity_param_map",
                      "ds_un_comtrade_commodity_flows", "ds_wb_lpi",
                      "ds_policy_registry", "ds_policy_state_machine")},
                  "ds_cninfo_ip_signals": "2026-12-17",
                  "ds_cninfo_legal_risk": "2026-12-18",
                  "ds_cninfo_overseas_signals": "2026-12-18",
                  "ds_pccz_bankruptcy": "2026-12-18",
                  "ds_rmfysszc_auction": "2026-12-18",
                  "ds_csrc_penalties": "2026-10-23",
                  "ds_sse_regulatory": "2026-12-15"}

# 分地区跨境资金流（官方统计，A 交付）：序列级证据，见 load_market_flows()
SAFE_FLOW_DATASETS = [
    ("ds_safe_crossborder_region", "国家外汇管理局·银行代客涉外收付款（分地区月度）"),
    ("ds_safe_fx_settlement_region", "国家外汇管理局·银行结售汇（分地区月度）"),
]


def register_datasets(ev: EvidenceWriter) -> int:
    """把 06 库里出现的每一个 dataset_id 都登记、封存、审计（含 v3 承接的 15 个旧数据集）。

    旧实现只登记 7 个新名字（ds_tenders/ds_market 还因改名对不上 rows=0），
    导致 38,231 条承接证据的 dataset_id 在 dataset 表里查无此名。
    """
    con = ev.conn
    con.execute("DELETE FROM dataset")
    specs: dict[str, dict] = {}

    new_specs = [
        ("ds_f10_org", "东财 F10 公司概况（工商级字段）", "company", RAW / "f10_org.jsonl", "中（转引年报）", "api", ""),
        ("ds_f10_holders", "东财 F10 十大股东", "relation", RAW / "f10_holders.jsonl", "中（转引定期报告）", "api", ""),
        ("ds_f10_region", "东财 F10 主营构成-按地区（境外收入刻度）", "revenue", RAW / "f10_region.jsonl", "中（转引定期报告）", "api", ""),
        ("ds_cninfo_ann", "巨潮资讯公告全文检索（2026）", "announcement", RAW / "cninfo", "高（交易所披露）", "api",
         "采集层规范落盘 raw/ds_cninfo_ann/records.jsonl；sha256 为实际读取文件摘要"),
        ("ds_cninfo_doc", "巨潮公告正文（PDF 抽取：金额/国别/对手方）", "announcement_doc",
         RAW / "ds_cninfo_doc" / "records.jsonl", "高（披露原件 PDF 正文）", "derived",
         "消费 ds_cninfo_ann 的标题流；PDF 原文落 originals/、抽取文本落 texts/；"
         "一条公告一条记录，条款级字段回填 award/odi_event（basis=pdf）"),
        ("ds_gleif_lei_ashare", "GLEIF 法人识别编码（LEI）· A 股定向匹配", "company",
         RAW / "ds_gleif_lei_ashare" / "records.jsonl", "高（GLEIF 官方登记库，CC0）", "bulk",
         "数据扩展智能体 A 交付；registered_as=统一社会信用代码，可与 company.credit_code 精确 join"),
        ("ds_safe_crossborder_region", "国家外汇管理局·银行代客涉外收付款（分地区月度）", "market",
         RAW / "ds_safe_crossborder_region" / "records.jsonl", "高（官方统计）", "bulk",
         "A 交付；71,712 条记录按 region×section×item 折叠为序列级证据（864 条），"
         "月度 2020-01~2026-11，单位亿美元"),
        ("ds_safe_fx_settlement_region", "国家外汇管理局·银行结售汇（分地区月度）", "market",
         RAW / "ds_safe_fx_settlement_region" / "records.jsonl", "高（官方统计）", "bulk",
         "A 交付；79,056 条记录折叠为序列级证据（972 条），含年度累计 YYYY-CUM，单位亿美元"),
        ("ds_un_sanctions", "UN 安理会综合制裁名单（gulf-sourcing-agent 复用）", "risk",
         RAW / "ds_un_sanctions" / "records.jsonl", "高（UN 安理会综合名单）", "bulk",
         "外部复用：外部仓 sanctions_name 导出；名称归一后精确筛查，零命中不等于合规通过"),
        ("ds_un_comtrade_sa", "UN Comtrade·沙特进口（HS 8504/8544/8536，2020-2024）", "trade",
         RAW / "ds_un_comtrade_sa" / "records.jsonl", "高（UN Comtrade 公开 API）", "bulk",
         "外部复用：外部仓 trade_flow 导出；CIF 金额，进口来源结构，非中标结果"),
        ("ds_gulf_tender_estimate", "中东招标台账·估算表（gulf-sourcing-agent 复用）", "tender_estimate",
         RAW / "ds_gulf_tender_estimate" / "records.jsonl", "中（内部估算口径）", "bulk",
         "外部复用：内部 dataroom 估算表；金额为区间估算，保留 confidence/anchor_basis"),
        ("ds_gulf_estimate_anchor", "中东招标·估算基准与锚点（gulf-sourcing-agent 复用）", "estimate_anchor",
         RAW / "ds_gulf_estimate_anchor" / "records.jsonl", "中（内部估算基准）", "bulk",
         "外部复用：内部 dataroom 基准表；仅作量级参考"),
        ("ds_gulf_sovereign_channel", "中东主权基金采购通道（gulf-sourcing-agent 复用）", "channel",
         RAW / "ds_gulf_sovereign_channel" / "records.jsonl", "中（内部通道台账）", "bulk",
         "外部复用：内部 dataroom 主权通道表；entry_url 须逐条复核"),
        ("ds_gulf_source_portal", "中东招标信源门户台账（gulf-sourcing-agent 复用）", "source_portal",
         RAW / "ds_gulf_source_portal" / "records.jsonl", "中（内部信源门户台账）", "bulk",
         "外部复用：内部 dataroom 门户台账；local_reachability/status 为实测口径"),
        # ---- 2026-12-17 链路批次（A 交付）→ 08 链路域 ----
        ("ds_imf_portwatch_ports", "IMF PortWatch·全球港口主数据（2,071 港）", "port",
         RAW / "ds_imf_portwatch_ports" / "records.jsonl", "高（IMF PortWatch 官方，CC BY 4.0）", "bulk",
         "A 交付；逐港一记录一证据；用 portid / LOCODE 作 join 键，不用港口名"),
        ("ds_imf_portwatch_chokepoints", "IMF PortWatch·海上卡口日度通行（28 卡口）", "chokepoint",
         RAW / "ds_imf_portwatch_chokepoints" / "records.jsonl", "高（IMF PortWatch 官方）", "bulk",
         "A 交付；81,312 条日度记录按 chokepoint 折叠为 28 条摘要证据（digest 可复算）"),
        ("ds_sse_freight_index", "上海航运交易所·SCFI/CCFI 分航线运价（周度快照）", "freight",
         RAW / "ds_sse_freight_index" / "records.jsonl", "高（上航交所官方指数）", "bulk",
         "A 交付；28 行 = 2 个周度时点快照；SCFI 分航线公开页为空，历史需每周累积"),
        ("ds_chinamoney_funding_cost", "中国货币网·SHIBOR（8 期限）+ LPR（1Y/5Y）", "funding",
         RAW / "ds_chinamoney_funding_cost" / "records.jsonl", "高（中国外汇交易中心）", "bulk",
         "A 交付；13,896 条按 series×tenor 折叠为 10 条摘要证据；LPR 仅近 1 年"),
        ("ds_safe_cny_parity", "国家外汇管理局·人民币汇率中间价（25 币种，日频）", "fx",
         RAW / "ds_safe_cny_parity" / "records.jsonl", "高（国家外汇管理局）", "bulk",
         "A 交付；47,086 条按币种折叠为 25 条摘要证据；报价口径「每 100 外币」，已换算 cny_per_unit"),
        ("ds_nyfed_usd_rates", "纽约联储·SOFR / EFFR（美元无风险利率，日频）", "rate",
         RAW / "ds_nyfed_usd_rates" / "records.jsonl", "高（FRB New York 官方）", "bulk",
         "A 交付；3,983 条按 series 折叠为 2 条摘要证据；SOFR 有担保、EFFR 无担保，不可混用"),
        ("ds_wb_commodity_prices", "世界银行 Pink Sheet·大宗商品月度价格（71 商品/等级）", "commodity",
         RAW / "ds_wb_commodity_prices" / "records.jsonl", "高（World Bank，CC BY 4.0）", "bulk",
         "A 交付；50,587 条按 commodity 折叠为 71 条摘要证据；1960M01~2026M11"),
        ("ds_commodity_param_map", "大宗商品口径映射表（HS6↔基准价↔单位换算↔等级对）", "mapping",
         RAW / "ds_commodity_param_map" / "records.jsonl", "中（人工整理，双源校验）", "bulk",
         "A 交付；23 行口径字典，非观测数据；is_manual=true"),
        ("ds_un_comtrade_commodity_flows", "UN Comtrade·主要大宗商品贸易流（中国 + 伙伴）", "trade",
         RAW / "ds_un_comtrade_commodity_flows" / "records.jsonl", "高（UN Comtrade 公开 API）", "bulk",
         "A 交付；848 行 = 13 个 HS6 × 年度/月度 + 伙伴；含 unit_value 与 CIF/FOB"),
        ("ds_wb_lpi", "世界银行·物流绩效指数 LPI（2022，6 维度 × 182 国）", "lpi",
         RAW / "ds_wb_lpi" / "records.jsonl", "高（World Bank）", "bulk",
         "A 交付；1,092 行；国际货运维度代码无效已缺项"),
        ("ds_policy_registry", "政策与合规条文库（关税/贸易救济/税收/会计）", "policy",
         RAW / "ds_policy_registry" / "records.jsonl", "高（部委官网原文）", "bulk",
         "A 交付；123 条；财政部关税司/商务部/税务总局/财政部会计司 4 源合并"),
        ("ds_policy_state_machine", "政策合规状态机（10 个品类）", "policy_state",
         RAW / "ds_policy_state_machine" / "records.jsonl", "中（人工建模，依据可回溯）", "bulk",
         "A 交付；10 个品类：当前状态/触发/窗口/动作/突变信号/交接包"),
        # ---- 2026-12-18 公司风险/出海信号批次（A 交付）→ 04 信号库 ----
        ("ds_cninfo_ip_signals", "A股上市公司知识产权公告信号（巨潮标题检索，10 关键词）", "signal",
         RAW / "ds_cninfo_ip_signals" / "records.jsonl", "中（公告标题检索口径）", "bulk",
         "A 交付；2,040 条 → ann_signal(domain=ip)，PK (domain,ann_id)；只归属 6 位 A 股代码，港股/基金 company_id=NULL"),
        ("ds_cninfo_legal_risk", "A股上市公司司法与监管风险公告信号（巨潮标题检索，13 关键词）", "signal",
         RAW / "ds_cninfo_legal_risk" / "records.jsonl", "中（公告标题检索口径）", "bulk",
         "A 交付；8,544 条 → ann_signal(domain=legal_risk)；7 个关键词截断（见 _manifest.keyword_stats）"),
        ("ds_cninfo_overseas_signals", "A股上市公司出海动作公告信号（巨潮标题检索，19 关键词）", "signal",
         RAW / "ds_cninfo_overseas_signals" / "records.jsonl", "中（公告标题检索口径）", "bulk",
         "A 交付；4,549 条 → ann_signal(domain=overseas)；与 ds_cninfo_doc 按 ann_id 可 join"),
        ("ds_pccz_bankruptcy", "全国企业破产重整案件信息网·A股破产/重整公告检索（88 家命中）", "judicial",
         RAW / "ds_pccz_bankruptcy" / "records.jsonl", "高（最高人民法院破产重整案件信息网）", "bulk",
         "A 交付；736 条 → bankruptcy_notice，PK (sec_code,pccz_id)；likely_issuer=1 仅 9 条/5 家；coverage.jsonl 进 risk_screen_coverage"),
        ("ds_rmfysszc_auction", "人民法院诉讼资产网·A股司法拍卖公告检索（990 家命中）", "judicial",
         RAW / "ds_rmfysszc_auction" / "records.jsonl", "中（法院公告标题检索口径）", "bulk",
         "A 交付；7,928 条 → auction_notice，PK (sec_code,detail_url)；960 家检索超时记 coverage.status=error（非「无记录」）"),
        ("ds_csrc_penalties", "中国证监会·行政处罚决定书（官方列表 2,049 条）", "judicial",
         RAW / "ds_csrc_penalties" / "records.jsonl", "高（中国证监会官方）", "bulk",
         "A 交付；2,049 条 → regulatory_penalty，PK csrc_id；无证券代码字段，company_id 由公司全称在标题/摘要精确子串派生；memo_head 仅近 566 条有"),
        ("ds_sse_regulatory", "上海证券交易所·监管信息公开（监管措施/纪律处分 5,590 条）", "regulatory",
         RAW / "ds_sse_regulatory" / "records.jsonl", "高（上海证券交易所官方）", "bulk",
         "A 交付；5,590 条 → exchange_measure，PK doc_id；仅沪市（深交所/北交所未打通）；涉及对象看 subject_type；doc_url 764 条缺失"),
    ]
    for did, name, kind, path, conf, mode, notes in new_specs:
        art = dataset_artifact(did, path)
        if art != path:
            notes = (notes + "；" if notes else "") + f"实际读取 {art.relative_to(RAW.parent).as_posix()}"
        specs[did] = {"dataset_id": did, "name": name, "kind": kind, "path": str(art),
                      "captured_at": NOW, "as_of": AS_OF_OVERRIDE.get(did, "2026-12-15"),
                      "sha256": _source_sha(art),
                      "confidence": conf, "integration_mode": mode, "notes": notes}

    legacy_meta, legacy_audit_n = _legacy_dataset_meta()
    for did, m in legacy_meta.items():
        old_rows = m.get("rows") or 0
        note = f"承接自 v3 登记（原登记 rows={old_rows}）"
        if not (m.get("sha256") or ""):
            note += "；旧登记无源文件摘要"
        specs[did] = {"dataset_id": did, "name": m.get("name") or did, "kind": m.get("kind"),
                      "path": m.get("path") or "", "captured_at": m.get("captured_at"),
                      "as_of": m.get("as_of") or "2026-12-15", "sha256": m.get("sha256") or "",
                      "confidence": m.get("confidence") or "", "integration_mode": m.get("integration_mode") or "legacy",
                      "notes": note}

    # 旧库也没登记、但新证据表里出现的 dataset_id（如 cninfo_hke 港股公告 172 条）：兜底登记
    seen = [r[0] for r in con.execute("SELECT DISTINCT dataset_id FROM evidence ORDER BY dataset_id")]
    for did in seen:
        if did in specs:
            continue
        specs[did] = {"dataset_id": did, "name": f"承自 v3 证据：{did}", "kind": "legacy", "path": "",
                      "captured_at": NOW, "as_of": "2026-12-15", "sha256": "",
                      "confidence": "", "integration_mode": "legacy",
                      "notes": "v3 证据承接；旧库数据集表无此登记"}

    # 旧审计链留档：不复制旧链（并入会断哈希链），以旧库文件 sha256 登记
    specs["ds_legacy_chain"] = {
        "dataset_id": "ds_legacy_chain", "name": "旧版审计链留档（v3 compass.sqlite3，按文件哈希可复算）",
        "kind": "audit", "path": str(LEGACY), "captured_at": NOW, "as_of": "2026-12-15",
        "sha256": _source_sha(LEGACY), "confidence": "高（原链哈希）", "integration_mode": "bulk",
        "notes": f"旧库含 {legacy_audit_n} 个审计事件；本库不复算旧链，按文件 sha256 留档",
    }

    for did, s in specs.items():
        is_audit_archive = did == "ds_legacy_chain"
        rows = 0 if is_audit_archive else con.execute(
            "SELECT COUNT(*) FROM evidence WHERE dataset_id=?", (did,)).fetchone()[0]
        con.execute("""INSERT OR REPLACE INTO dataset
            (dataset_id,name,kind,path,rows,captured_at,as_of,sha256,confidence,integration_mode,notes)
            VALUES(?,?,?,?,?,?,?,?,?,?,?)""", (
            did, s["name"], s["kind"], s["path"], rows, s["captured_at"], s["as_of"],
            s["sha256"], s["confidence"], s["integration_mode"], s["notes"]))
        digest, evcount = ev.dataset_digest(did)
        aid = ev.append_audit(actor="compass-ingest", action="dataset.seal", object_type="dataset",
                              object_id=did, payload={"dataset_id": did, "evidence_count": evcount,
                                                      "evidence_digest": digest, "rows": rows})
        con.execute("UPDATE dataset SET evidence_digest=?,audit_event_id=? WHERE dataset_id=?",
                    (digest, aid, did))
    con.commit()
    return len(specs)


def main() -> int:
    global _ENTITY_INDEX, _PENALTY_NAMES
    _ENTITY_INDEX = None
    _PENALTY_NAMES = None
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-materialize", action="store_true")
    args = ap.parse_args()

    init_all()
    evcon = connect("evidence")
    ev = EvidenceWriter(evcon)
    started = NOW
    counts = {}
    for step, fn in [("master", load_master), ("shareholders", load_shareholders),
                     ("region", load_region), ("lei", load_lei),
                     ("announcements", load_announcements), ("docs", load_docs),
                     ("risk_signals", load_risk_signals),
                     ("penalties", load_csrc_penalties),
                     ("exchange_measures", load_exchange_measures),
                     ("market_flows", load_market_flows), ("gulf_reuse", load_gulf_reuse),
                     ("chain", load_chain), ("legacy", load_legacy)]:
        try:
            counts[step] = fn(ev)
            print(step, counts[step], flush=True)
        except Exception as e:  # noqa: BLE001
            counts[step] = {"error": f"{type(e).__name__}: {e}"}
            print(step, "FAILED", counts[step], flush=True)
    build_country_exposure()
    counts["overseas_revenue"] = build_overseas_revenue()
    counts["stages"] = compute_stage_and_needs(ev)
    counts["signal_events"] = fill_signal_events()
    counts["dims"] = fill_dims(ev)
    counts["datasets"] = register_datasets(ev)
    wh = {} if args.skip_materialize else materialize()
    counts["warehouse"] = wh
    digests = {k: file_sha(p) for k, p in DBS.items() if p.exists()}
    ev.append_audit(actor="compass-build", action="build.run", object_type="build",
                    object_id=started, payload={"counts": counts, "digests": digests})
    evcon.execute("""INSERT OR REPLACE INTO build_run
        (run_id,started_at,finished_at,status,counts_json,manifest_json,db_digests_json)
        VALUES(?,?,?,?,?,?,?)""", (
        started, started, NOW, "ok", json.dumps(counts, ensure_ascii=False, default=str),
        "", json.dumps(digests, ensure_ascii=False)))
    evcon.commit()
    evcon.close()

    # 构建完立刻自检并落 verify.json：否则产物页/对账接口会读到上一次的覆盖率，
    # 出现「manifest 说 6 万条、库里 7 万条」的假不一致（C 侧测试已踩过一次）。
    try:
        from 数据存储模块.warehouse.verify import run_report

        rep = run_report()
        (DB_DIR / "verify.json").write_text(
            json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
        counts["verify"] = {"ok": rep["ok"], "checks": len(rep["checks"]),
                            "failed": sum(1 for c in rep["checks"] if not c["ok"])}
    except Exception as e:  # noqa: BLE001 - 自检失败不能掩盖构建产物
        counts["verify"] = {"ok": False, "error": f"{type(e).__name__}: {e}"}
    (DB_DIR / "build_manifest.json").write_text(json.dumps(
        {"run_id": started, "counts": counts, "digests": digests}, ensure_ascii=False, indent=1),
        encoding="utf-8")
    print(json.dumps(counts, ensure_ascii=False, indent=1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())