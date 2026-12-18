# -*- coding: utf-8 -*-
"""Turn the announcement landing zone into warehouse rows.

Landing zone vs warehouse
-------------------------
``数据存储模块/cache/announcements.jsonl`` keeps **every** title pulled from the
exchange (tens of thousands), so nothing is lost and the history can be re-scored
when rules improve. The warehouse only takes the rows that pass the relevance
gate, and each of those gets an evidence object with a SHA-256 and a link back to
the PDF. That split is why the product can claim both "complete collection" and
"curated traceability" without contradiction.

Relevance gate (deterministic, documented, testable)
---------------------------------------------------
1. 文书类型噪声先剔除（投资者关系、评级、分红、回购…），除非标题同时含国别；
2. 动作优先序 award > ma > invest > contract > build > operate > finance > patent > risk；
3. 泛动词（contract/invest/build/operate）必须陪跑"国别或金额"，否则视为国内事务；
4. 司法类动作只保留给"已有出海证据"的主体，避免国内诉讼淹没有效信号；
5. 同一公告只出一条主信号，命中词全部写进 matched 供复核。
"""
from __future__ import annotations

import json
import re
import sqlite3
from collections import Counter
from datetime import date, timedelta
from typing import Any

from 数据分析模块.core.config import AS_OF, HOT_DAYS
from 数据分析模块.core.db import insert, utc_now
from 数据分析模块.core.evidence import EvidenceWriter, seal_dataset
from 数据分析模块.core.extract import (
    ACTION_STAGE, STAGE_OF_ACTION_LABEL, WEAK_ONLY, amount_of, classify,
    find_countries, find_region, is_noise, is_overseas, sector_of,
)
from 数据分析模块.core.normalize import clean_text, norm_name, parse_date, stable_id
from 数据分析模块.core.registry import grade_of
from 数据分析模块.core.stage import STAGE_LABEL
from . import announcements as crawler

SIGNAL_TYPE = {
    "award": "overseas_award", "contract": "overseas_contract", "invest": "overseas_invest",
    "ma": "overseas_ma", "build": "overseas_build", "operate": "overseas_operate",
    "finance": "overseas_finance", "patent": "overseas_patent", "risk": "overseas_risk",
}
GRADE_CONF = {"L1": "高", "L2": "中", "L3": "低", "L4": "低"}
PRIORITY = ["award", "ma", "invest", "contract", "build", "operate", "finance", "patent", "risk"]

AMOUNT_RE = re.compile(r"\d[\d,]*(?:\.\d+)?\s*(?:亿|万)?\s*(?:美元|人民币|元|欧元|港元|雷亚尔|日元)")

# H 股/A+H 公司在内地披露时会带"海外监管公告"字样，这是**披露渠道**而不是业务动作。
# 不剥离会把上千条纯境内事务（境内债券付息、境内政府框架协议）误判成出海。
REG_PREFIX = re.compile(r"^\s*(?:海外|境外)?监管公告\s*[-－—–~～:：]?\s*")

# A+H 公司的港股标题常带" H股公告-海外监管公告- "这样的**披露渠道链**。渠道不是业务动作，
# 更不能因为渠道里出现"海外"二字就把一条境内票据上市通告判成出海。
CHANNEL_PREFIX = re.compile(r"^\s*(?:H股公告|A股公告|公告|通函)\s*[-－—–~～:：]?\s*")

# H 股公司的公告正文/标题常写"香港联合交易所有限公司""联交所上市规则"——这是**上市地**，
# 不是业务落点。若不剥离，几乎每一条 H 股日常公告都会被判成"中国香港"出海。
LISTING_VENUE = re.compile(
    r"香港联合交易所有限公司|香港联合交易所|香港联交所|联交所|香港交易所|"
    r"香港交易及结算所有限公司|HKEX|Stock Exchange of Hong Kong", re.I)


def probe_title(title: str) -> str:
    """Title with disclosure-channel and listing-venue noise removed, used for extraction."""
    s = clean_text(title)
    for _ in range(4):
        s2 = REG_PREFIX.sub("", s)
        s2 = CHANNEL_PREFIX.sub("", s2) if s2 == s else s2
        if s2 == s:
            break
        s = s2
    return LISTING_VENUE.sub("", s)


def _detail_url(sec_code: str, ann_id: str, org_id: str, published_at: str) -> str:
    day = (published_at or "")[:10]
    return ("http://www.cninfo.com.cn/new/disclosure/detail?stockCode=%s&announcementId=%s"
            "&orgId=%s&announcementTime=%s" % (sec_code, ann_id, org_id, day))


def _entity_names(title: str) -> list[tuple[str, str]]:
    """Literal company names disclosed in the title, with the role they play."""
    out: list[tuple[str, str]] = []
    s = clean_text(title)
    pat = re.compile(r"(?:设立|新设|投资设立|注册成立|增资)(?:全资|控股|参股)?(?:子公司|孙公司)?[：: ]?"
                     r"([\u4e00-\u9fa5A-Za-z0-9（）()·]{2,40}?)(?:有限公司|有限责任公司|公司)")
    for m in pat.finditer(s):
        name = m.group(1).strip()
        if len(name) >= 3 and name not in [n for n, _ in out]:
            out.append((name, "subsidiary"))
    pat2 = re.compile(r"(?:收购|并购|购入)([\u4e00-\u9fa5A-Za-z0-9（）()·]{2,40}?)(?:公司|股权|股份)")
    for m in pat2.finditer(s):
        name = m.group(1).strip()
        if len(name) >= 3 and name not in [n for n, _ in out]:
            out.append((name, "target"))
    return out


def _resolve_entity(conn: sqlite3.Connection, sec_code: str, sec_name: str,
                    create: bool = False) -> tuple[str, str, str]:
    """Return (entity_id, display_name, industry).

    ``create=False`` 只解析不建档：解析阶段会看到大量最终被闸门丢掉的标题，
    若此时就 insert，会留下一批"没有信号的孤儿主体"，污染企业雷达与需求覆盖。
    真正入库时（``_write``）再调用一次并 ``create=True``。
    """
    code = clean_text(sec_code)
    name = clean_text(sec_name)
    if code:
        row = conn.execute("SELECT entity_id,name,industry FROM entities WHERE ticker LIKE ?",
                           (code + "%",)).fetchone()
        if row:
            return row["entity_id"], row["name"], row["industry"] or ""
    if name:
        row = conn.execute("SELECT entity_id,name,industry FROM entities WHERE name=?", (name,)).fetchone()
        if row:
            return row["entity_id"], row["name"], row["industry"] or ""
    master = None
    if code:
        master = conn.execute("SELECT code,abbr,full_name,industry,province,csrc_industry,email,website "
                              "FROM a_share_companies WHERE code=?", (code,)).fetchone()
    eid = stable_id("ent", code or name, length=6)
    industry = (master["industry"] if master else "") or ""
    display = (master["abbr"] if master and master["abbr"] else name) or code
    if not create:
        return eid, display, industry
    insert(conn, "entities", {
        "entity_id": eid, "name": display, "name_en": "", "entity_type": "listed",
        "ownership": "上市/公众公司", "country": "中国", "industry": industry,
        "ticker": code, "website": (master["website"] if master else "") or "",
        "profile": "", "stage": "S0", "stage_label": STAGE_LABEL["S0"], "heat": 0,
        "is_target": 1, "is_group": 0, "source_dataset": "cninfo_ann",
        "evidence_id": "", "meta_json": json.dumps({
            "full_name": (master["full_name"] if master else ""),
            "province": (master["province"] if master else ""),
            "csrc_industry": (master["csrc_industry"] if master else ""),
            "email": (master["email"] if master else ""),
            "origin": "公告主体首次出现时自动建档",
        }, ensure_ascii=False),
        "created_at": utc_now(), "source_grade": "L1",
        "risk_level": "low", "risk_score": 0, "first_seen": AS_OF, "last_seen": AS_OF,
        "signal_count": 0, "country_count": 0,
    })
    if name:
        insert(conn, "entity_aliases", {
            "alias_id": stable_id("al", eid, name, length=10), "entity_id": eid,
            "alias": name, "normalized": norm_name(name), "kind": "short",
            "source": "cninfo_ann", "confidence": "高",
        })
    return eid, display, industry


def _parse(conn: sqlite3.Connection, rec: dict[str, Any]) -> dict[str, Any] | None:
    title = clean_text(rec.get("title"))
    if not title:
        return None
    probe = probe_title(title)
    countries = find_countries(probe)
    if is_noise(probe) and not countries:
        return None
    # 动作判定要去掉公司名再匹配：否则"建设银行""中国建筑"会因为名字里的"建设/建筑"
    # 被误判成开工/签约，一条赎回境外债的公告会被读成"在建设交付"。
    core = probe
    for nm in (clean_text(rec.get("sec_name")), clean_text(rec.get("sec_name")).replace("股份", "")):
        if nm and len(nm) >= 4 and nm in core:
            core = core.replace(nm, "")
    acts = classify(core or probe)
    if not acts:
        return None
    overseas = is_overseas(probe)
    region = find_region(probe)
    amount_low, amount_high, cur = amount_of(probe)
    matched_amount = AMOUNT_RE.search(probe)
    # 额度 ≠ 交易额：中期票据计划、授信额度、发行上限这类"天花板"金额不能当合同额，
    # 否则一个 400 亿美元 MTN 计划会被当成 400 亿美元的跨境结算流量。
    scope = "deal"
    if matched_amount and re.search(r"计划|额度|上限|programme|Programme", probe):
        scope = "programme"
        amount_low = amount_high = None

    valid = [a for a in acts if a["action"] not in WEAK_ONLY or countries or amount_low is not None or overseas]
    if not valid:
        return None
    valid.sort(key=lambda a: PRIORITY.index(a["action"]) if a["action"] in PRIORITY else 99)
    primary = valid[0]
    action = primary["action"]

    # 硬闸门：非风险类信号必须落在"出海语境"内（有海外/境外词，或点了具体国别）。
    # 只有司法类允许先放行，交给二趟"该主体是否已有出海证据"再判。
    if action != "risk" and not (overseas or countries):
        return None

    code = clean_text(rec.get("sec_code"))
    name = clean_text(rec.get("sec_name"))
    eid, display, industry = _resolve_entity(conn, code, name)
    country = "、".join(countries[:4]) if countries else (region or ("多国/待核" if overseas else ""))
    sector = sector_of(probe)
    if sector == "综合":
        sector = clean_text(industry) or "综合"
    published = rec.get("published_at") or ""
    event_date = parse_date(published) or ""
    return {
        "rec": rec, "title": title, "probe": probe, "acts": acts, "action": action,
        "matched": "；".join(a["matched"] for a in valid)[:200],
        "action_label": STAGE_OF_ACTION_LABEL.get(action, ""),
        "overseas": overseas, "countries": countries, "region": region,
        "country": country, "sector": sector, "amount_low": amount_low, "amount_high": amount_high,
        "amount_text": (matched_amount.group(0) if matched_amount else ""),
        "amount_scope": scope,
        "currency": cur, "code": code, "name": name, "eid": eid, "display": display,
        "published": published, "event_date": event_date,
        "grade": grade_of("cninfo_hke" if rec.get("column") == "hke" else "cninfo_ann"),
        # 风险事件不推进阶段：阶段只由"业务动作"决定，否则一条诉讼就会把主体推到 S2
        "stage": "" if action == "risk" else ACTION_STAGE.get(action, "S1"),
        "risk_type": _risk_type(title) if action == "risk" else "",
    }


def _risk_type(title: str) -> str:
    for kw, rt in (("仲裁", "arbitration"), ("被执行", "execution"), ("失信", "dishonest"),
                   ("破产", "bankruptcy"), ("重整", "bankruptcy"), ("处罚", "penalty"),
                   ("监管", "penalty"), ("冻结", "execution"), ("查封", "execution")):
        if kw in title:
            return rt
    return "litigation"


def _write(conn: sqlite3.Connection, writer: EvidenceWriter, p: dict[str, Any], hot_from: str) -> None:
    rec = p["rec"]
    # 到这里才是"确定入库"，主体此时才建档
    _resolve_entity(conn, p["code"], p["name"], create=True)
    url = _detail_url(p["code"], rec.get("ann_id", ""), rec.get("org_id", ""), p["published"])
    ds = "cninfo_hke" if rec.get("column") == "hke" else "cninfo_ann"
    ev = writer.add(
        ds, source_file=rec.get("pdf_url") or url, sheet=rec.get("market", ""), row_no=None,
        url=url, captured_at=p["published"] or AS_OF,
        reliability="%s %s" % (p["grade"], rec.get("market", "")),
        excerpt=p["title"][:300],
        raw={"ann_id": rec.get("ann_id"), "sec_code": p["code"], "sec_name": p["name"],
             "title": p["title"], "published": p["published"], "pdf": rec.get("pdf_url"),
             "via": rec.get("via"), "actions": [a["action"] for a in p["acts"]],
             "countries": p["countries"], "region": p["region"]},
    )
    insert(conn, "announcements", {
        "ann_id": rec.get("ann_id"), "source_id": ds, "market": rec.get("market", ""),
        "sec_code": p["code"], "sec_name": p["name"], "org_id": rec.get("org_id", ""),
        "title": p["title"], "published_at": p["published"], "url": url,
        "pdf_url": rec.get("pdf_url", ""), "announcement_type": rec.get("announcement_type", ""),
        "via": rec.get("via", ""), "action": p["action"], "action_label": p["action_label"],
        "matched": p["matched"], "countries": ",".join(p["countries"]), "region": p["region"],
        "sector": p["sector"], "is_overseas": 1 if p["overseas"] else 0,
        "amount_text": p["amount_text"], "amount_usd_low": p["amount_low"],
        "amount_usd_high": p["amount_high"], "stage": p["stage"], "entity_id": p["eid"],
        "evidence_id": ev,
        "raw_json": json.dumps({"via": rec.get("via"), "actions": [a["action"] for a in p["acts"]],
                                "amount_scope": p["amount_scope"]},
                               ensure_ascii=False),
    })
    sig_id = stable_id("sig", rec.get("ann_id"), p["action"], length=14)
    insert(conn, "signals", {
        "signal_id": sig_id, "entity_id": p["eid"], "entity_name": p["display"],
        "signal_type": SIGNAL_TYPE.get(p["action"], "overseas_dynamic"),
        "title": p["title"], "summary": "%s · %s · %s" % (p["action_label"] or p["action"],
                                                         p["country"] or "—", p["sector"]),
        "country": p["country"], "sector": p["sector"], "stage": p["stage"],
        "stage_label": "风险事件" if p["action"] == "risk" else STAGE_LABEL.get(p["stage"], ""),
        "event_date": p["event_date"] or None,
        "detected_at": AS_OF, "amount_text": p["amount_text"],
        "amount_usd_low": p["amount_low"], "amount_usd_high": p["amount_high"],
        "is_estimate": 1 if p["amount_low"] is not None else 0,
        "confidence": GRADE_CONF.get(p["grade"], "中"), "source": "交易所公告（巨潮）",
        "source_url": url, "evidence_id": ev,
        "raw_json": json.dumps({"ann_id": rec.get("ann_id"), "pdf": rec.get("pdf_url")}, ensure_ascii=False),
        "action": p["action"], "action_label": p["action_label"], "matched": p["matched"][:120],
        "source_grade": p["grade"],
        "is_hot": 1 if p["event_date"] and p["event_date"] >= hot_from else 0,
    })
    if p["stage"] and p["action"] != "risk":
        insert(conn, "stage_events", {
            "se_id": stable_id("se", sig_id, p["stage"], length=14), "entity_id": p["eid"],
            "stage": p["stage"], "stage_label": STAGE_LABEL.get(p["stage"], ""),
            "observed_at": p["event_date"] or AS_OF, "basis_signal": p["title"][:120],
            "matched": p["matched"][:80], "country": p["country"], "evidence_id": ev,
            "is_transition": 0, "prev_stage": "",
        })

    if p["action"] in ("invest", "ma"):
        for oe_name, role in _entity_names(p["title"]):
            insert(conn, "overseas_entities", {
                "oe_id": stable_id("oe", p["eid"], oe_name, p["country"], length=14),
                "entity_id": p["eid"], "parent_name": p["display"],
                "name": oe_name, "name_local": "", "country": p["country"].split("、")[0],
                "city": "", "role": role, "reg_no": "",
                "established": p["event_date"] or "", "capital_text": p["amount_text"],
                "ownership_pct": "", "basis": "公告标题字面披露：%s" % p["title"][:120],
                "grade": p["grade"], "source_id": ds, "evidence_id": ev,
                "first_seen": p["event_date"] or AS_OF, "last_seen": p["event_date"] or AS_OF,
                "status": "已披露未核验",
            })
    if p["action"] == "patent" and (p["overseas"] or p["countries"]):
        insert(conn, "patents", {
            "patent_id": stable_id("pt", rec.get("ann_id"), p["title"], length=14),
            "entity_id": p["eid"], "entity_name": p["display"], "title": p["title"],
            "jurisdiction": p["country"] or "未披露", "app_no": "", "pub_no": "",
            "filed_at": p["event_date"] or "", "granted_at": p["event_date"] or "", "ipc": "",
            "status": "公告披露", "overseas": 1, "grade": p["grade"],
            "source_id": "cninfo_patent", "evidence_id": ev,
        })
    if p["action"] == "risk":
        risk_type = p["risk_type"] or "litigation"
        insert(conn, "risk_events", {
            "risk_id": stable_id("rk", rec.get("ann_id"), risk_type, length=14),
            "entity_id": p["eid"], "entity_name": p["display"], "risk_type": risk_type,
            "direction": "outbound" if p["overseas"] else "domestic",
            "title": p["title"], "counterparty": "", "court": "", "case_no": "",
            "amount_text": p["amount_text"], "amount_usd_m": p["amount_high"],
            "occurred_at": p["event_date"] or "", "grade": p["grade"], "source_id": ds,
            "proxy": 1, "evidence_id": ev,
            "raw_json": json.dumps({"matched": p["matched"]}, ensure_ascii=False),
        })


def ingest(conn: sqlite3.Connection, writer: EvidenceWriter) -> dict[str, Any]:
    rows = crawler.read_cache()
    state = crawler.cache_state()
    if not rows:
        raise RuntimeError(
            "公告落地区为空：先运行 python -m 数据分析模块.core.cli crawl --days 10（或设置 COMPASS_LIVE=0 跳过）")

    hot_from = (date.fromisoformat(AS_OF) - timedelta(days=HOT_DAYS)).isoformat()
    parsed = []
    for rec in rows:
        p = _parse(conn, rec)
        if p:
            parsed.append(p)

    # 司法类只保留给已有出海证据的主体
    overseas_by_entity = Counter(p["eid"] for p in parsed if p["overseas"] and p["action"] != "risk")
    kept: list[dict[str, Any]] = []
    dropped_risk = 0
    for p in parsed:
        if p["action"] == "risk" and not p["overseas"]:
            # 只保留"与海外业务直接相关"的风险：标题必须点到境外项目/国别，
            # 或该主体的出海证据已成规模（≥2 条非风险信号）且是仲裁/执行类需映射到具体项目的争议。
            weak_ok = (p["risk_type"] == "arbitration" and overseas_by_entity[p["eid"]] >= 2)
            if not weak_ok:
                dropped_risk += 1
                continue
        kept.append(p)

    for p in kept:
        _write(conn, writer, p, hot_from)

    by_action = Counter(p["action"] for p in kept)
    by_country: Counter = Counter()
    for p in kept:
        for c in p["countries"]:
            by_country[c] += 1
    stats = {
        "rows": len(kept),
        "landing_rows": len(rows),
        "parsed_rows": len(parsed),
        "dropped_risk_domestic": dropped_risk,
        "overseas_rows": sum(1 for p in kept if p["overseas"]),
        "entities": len({p["eid"] for p in kept}),
        "by_action": dict(by_action),
        "countries": len(by_country),
        "top_countries": dict(by_country.most_common(12)),
        "overseas_entities": int(conn.execute("SELECT COUNT(*) FROM overseas_entities").fetchone()[0]),
        "patents": int(conn.execute("SELECT COUNT(*) FROM patents").fetchone()[0]),
        "risk_events": int(conn.execute("SELECT COUNT(*) FROM risk_events").fetchone()[0]),
        "window": state.get("window", ["", ""]),
    }
    insert(conn, "datasets", {
        "dataset_id": "cninfo_ann", "name": "巨潮资讯·上市公司公告标题流（出海相关）",
        "kind": "announcement", "path": "数据存储模块/cache/announcements.jsonl",
        "sheet": "沪深A股,港股",
        "rows": len(kept), "fields_json": json.dumps(
            ["ann_id", "sec_code", "sec_name", "title", "published_at", "action", "countries",
             "amount_text", "stage", "evidence_id"], ensure_ascii=False),
        "captured_at": utc_now(), "as_of": AS_OF, "sha256": "",
        "confidence": "高（L1 一手披露，标题级）",
        "integration_mode": "live_api + landing_zone",
        "notes": "落地区保留全部标题 %d 条；入库为通过相关性闸门的 %d 条。PDF 链接保留供二级深读。" % (
            len(rows), len(kept)),
    })
    seal_dataset(conn, writer, "cninfo_ann", stats)
    return stats