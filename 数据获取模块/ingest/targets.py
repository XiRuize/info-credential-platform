# -*- coding: utf-8 -*-
from __future__ import annotations

import json
import re
import sqlite3
from collections import OrderedDict
from typing import Any

import openpyxl

from 数据分析模块.core.config import CAPTURE_TIME, PRODUCT_LINES, PRODUCT_DATA, SOURCES
from 数据分析模块.core.db import insert, utc_now
from 数据分析模块.core.evidence import EvidenceWriter, seal_dataset
from 数据分析模块.core.needs import (
    LINE_ORDER,
    build_needs,
    entity_heat,
    normalize_existing_needs,
)
from 数据分析模块.core.normalize import (
    clean_text,
    confidence_score,
    extract_amount_text,
    money_m,
    norm_name,
    parse_amount_usd,
    parse_date,
    stable_id,
)
from 数据分析模块.core.stage import STAGE_LABEL, STAGE_ORDER, infer_stage, stage_from_project_status, stage_label
from .common import col, register_dataset, sheet_records, source_meta

COUNTRY_TERMS: list[tuple[str, str]] = [
    ("印度尼西亚", "印尼"), ("沙特阿拉伯", "沙特"), ("阿联酋", "阿联酋"),
    ("哈萨克斯坦", "哈萨克斯坦"), ("塞浦路斯", "塞浦路斯"), ("埃塞俄比亚", "埃塞俄比亚"),
    ("罗马尼亚", "罗马尼亚"), ("马来西亚", "马来西亚"), ("墨西哥", "墨西哥"),
    ("新加坡", "新加坡"), ("印度", "印度"), ("印尼", "印尼"), ("沙特", "沙特"),
    ("阿曼", "阿曼"), ("卡塔尔", "卡塔尔"), ("科威特", "科威特"), ("巴林", "巴林"),
    ("埃及", "埃及"), ("土耳其", "土耳其"), ("以色列", "以色列"), ("约旦", "约旦"),
    ("伊拉克", "伊拉克"), ("伊朗", "伊朗"), ("摩洛哥", "摩洛哥"), ("突尼斯", "突尼斯"),
    ("阿尔及利亚", "阿尔及利亚"), ("肯尼亚", "肯尼亚"), ("加纳", "加纳"),
    ("智利", "智利"), ("巴西", "巴西"), ("美国", "美国"), ("加拿大", "加拿大"),
    ("北美", "北美"), ("欧洲", "欧洲"), ("德国", "德国"), ("荷兰", "荷兰"),
    ("法国", "法国"), ("英国", "英国"), ("希腊", "希腊"), ("越南", "越南"),
    ("泰国", "泰国"), ("老挝", "老挝"), ("柬埔寨", "柬埔寨"), ("孟加拉", "孟加拉"),
    ("巴基斯坦", "巴基斯坦"), ("菲律宾", "菲律宾"), ("澳大利亚", "澳大利亚"),
    ("俄罗斯", "俄罗斯"), ("喀麦隆", "喀麦隆"), ("中非", "中非"), ("秘鲁", "秘鲁"),
    ("阿根廷", "阿根廷"), ("哥伦比亚", "哥伦比亚"), ("南非", "南非"),
    ("香港", "中国香港"),
]


def infer_countries(text: str) -> list[str]:
    s = clean_text(text)
    found: list[str] = []
    for term, canonical in COUNTRY_TERMS:
        if term in s and canonical not in found:
            found.append(canonical)
    # avoid duplicate alias explosion: 印尼/印度尼西亚 are one country
    if "印尼" in found and "印度尼西亚" in found:
        found.remove("印度尼西亚")
    if "沙特" in found and "沙特阿拉伯" in found:
        found.remove("沙特阿拉伯")
    return found


def project_date(value: Any) -> str | None:
    d = parse_date(value)
    if d:
        return d
    s = clean_text(value)
    m = re.match(r"^(\d{4})-(\d{1,2})", s)
    if m:
        return "%s-%02d" % (m.group(1), int(m.group(2)))
    return None


def _extract_phone(note: str) -> str:
    m = re.search(r"(?:电话|手机|Tel)[：:\s]*([0-9+\-()（） ]{6,})", clean_text(note))
    return m.group(1).strip() if m else ""


def _load_entities_json() -> dict[str, Any]:
    p = PRODUCT_DATA / "entities.json"
    return json.loads(p.read_text(encoding="utf-8"))


def _load_contacts_json() -> dict[str, Any]:
    p = PRODUCT_DATA / "contacts.json"
    return json.loads(p.read_text(encoding="utf-8"))


def ingest(conn: sqlite3.Connection, writer: EvidenceWriter) -> dict[str, Any]:
    src_email = source_meta("outbound_email_ledger")
    src_entities = source_meta("existing_entities")
    entities_data = _load_entities_json()
    contacts_data = _load_contacts_json()
    e_path = src_entities["path"]
    register_dataset(conn, "existing_entities", rows=len(entities_data.get("entities", [])),
                     sheet="entities.json", fields=["entity", "needs", "projects", "benchmark"],
                     notes="由 数据分析模块/product_builders/build_entities.py 生成；保留 v0 的需求映射与证据文本")
    register_dataset(conn, "outbound_email_ledger", rows=0, sheet="邮箱台账+待核清单",
                     fields=["公司名称", "证券代码", "行业", "出海动态摘要", "动态日期", "邮箱", "来源URL", "置信度"])

    for code, name, category, desc in PRODUCT_LINES:
        insert(conn, "product_lines", {
            "code": code, "name": name, "category": category, "description": desc,
            "sort_order": [c for c, *_ in PRODUCT_LINES].index(code),
        })

    # Existing v0 groups -----------------------------------------------------
    group_names = [clean_text(e.get("name")) for e in entities_data.get("entities", [])]
    group_ids = {name: stable_id("ent", name, length=6) for name in group_names}
    ticker_by_group: dict[str, str] = {}
    for m in contacts_data.get("entity_match", []):
        g = clean_text(m.get("group"))
        if g and m.get("matched"):
            ticker_by_group[g] = clean_text(m["matched"][0].get("code"))
    existing_needs: dict[str, list[dict[str, Any]]] = {}
    for e in entities_data.get("entities", []):
        name = clean_text(e.get("name"))
        eid = group_ids[name]
        sectors = list((e.get("sectors") or {}).keys())
        countries = list((e.get("countries") or {}).keys())
        profile = "%s · 出海样本；项目 %s 个；覆盖 %s" % (
            clean_text(e.get("ownership")) or "企业", e.get("project_count", 0), "、".join(countries[:4]) or "待核")
        evidence_id = writer.add(
            "existing_entities", source_file=e_path, sheet="entities.json", row_no=None,
            captured_at=src_entities["captured_at"], reliability=clean_text((e.get("projects") or [{}])[0].get("confidence")),
            excerpt=f"{name} · {profile}", raw=e,
        )
        insert(conn, "entities", {
            "entity_id": eid, "name": name, "name_en": "", "entity_type": "group",
            "ownership": clean_text(e.get("ownership")), "country": "中国",
            "industry": " / ".join(sectors), "ticker": ticker_by_group.get(name, ""),
            "website": "", "profile": profile, "stage": "S0", "stage_label": STAGE_LABEL["S0"],
            "heat": 0, "is_target": 1, "is_group": 1,
            "source_dataset": "existing_entities", "evidence_id": evidence_id,
            "meta_json": json.dumps({
                "benchmark": e.get("benchmark"), "attrib_total_usd": e.get("attrib_total_usd"),
                "project_count": e.get("project_count"), "generated_from": "数据分析模块/data/entities.json",
            }, ensure_ascii=False),
            "created_at": utc_now(),
        })
        existing_needs[eid] = normalize_existing_needs(e.get("needs") or [])

    # Existing projects -> signals ------------------------------------------
    entity_names: dict[str, str] = {eid: name for name, eid in group_ids.items()}
    for e in entities_data.get("entities", []):
        group = clean_text(e.get("name"))
        eid = group_ids[group]
        for p in e.get("projects") or []:
            stage, label, _ = stage_from_project_status(p.get("status"))
            amount = p.get("attrib_usd") if p.get("attrib_usd") is not None else p.get("amount_usd")
            amount_m = money_m(amount)
            raw_evidence = writer.add(
                "existing_entities", source_file=e_path, sheet="entities.json", row_no=None,
                captured_at=src_entities["captured_at"], reliability=clean_text(p.get("confidence")),
                excerpt=f"{group} · {p.get('name')} · {p.get('country')} · {p.get('status')}",
                raw=p,
            )
            insert(conn, "signals", {
                "signal_id": stable_id("sig", eid, p.get("id"), "project", length=14),
                "entity_id": eid, "entity_name": group, "signal_type": "overseas_project",
                "title": clean_text(p.get("name")),
                "summary": "；".join(x for x in [
                    clean_text(p.get("scope")), clean_text(p.get("contractor")), clean_text(p.get("executor")),
                ] if x)[:1000],
                "country": clean_text(p.get("country")), "sector": clean_text(p.get("sector")),
                "stage": stage, "stage_label": label,
                "event_date": project_date(p.get("signed")),
                "detected_at": CAPTURE_TIME,
                "amount_text": (str(amount) + " 亿美元") if amount is not None else "",
                "amount_usd_low": amount_m, "amount_usd_high": amount_m,
                "is_estimate": 0, "confidence": clean_text(p.get("confidence")),
                "source": clean_text(p.get("source")), "source_url": "",
                "evidence_id": raw_evidence,
                "raw_json": json.dumps(p, ensure_ascii=False),
            })

    # Outbound email ledger --------------------------------------------------
    wb = openpyxl.load_workbook(src_email["path"], read_only=True, data_only=True)
    ws = wb["邮箱台账"]
    dynamic_groups: "OrderedDict[str, list[dict[str, Any]]]" = OrderedDict()
    contact_rows = 0
    new_entity_by_code: dict[str, str] = {}
    new_entity_by_name: dict[str, str] = {}
    for row_no, rec, raw in sheet_records(ws, header_row=1):
        name = clean_text(col(rec, "公司名称"))
        code = clean_text(col(rec, "证券代码"))
        if not name:
            continue
        email = clean_text(col(rec, "邮箱"))
        evidence_id = writer.add(
            "outbound_email_ledger", source_file=src_email["path"], sheet="邮箱台账", row_no=row_no,
            url=clean_text(col(rec, "来源URL")), captured_at=src_email["captured_at"],
            reliability=clean_text(col(rec, "置信度")),
            excerpt=f"{name} · {clean_text(col(rec, '动态日期'))} · {clean_text(col(rec, '出海动态摘要'))[:180]}",
            raw=rec,
        )
        # entity resolution: exact group name first, then ticker, then name
        eid = group_ids.get(name)
        if not eid:
            for code_key, eid_key in list(new_entity_by_code.items()):
                pass
            eid = new_entity_by_code.get(code) or new_entity_by_name.get(norm_name(name))
        if not eid:
            eid = stable_id("ent", code or name, length=6)
            new_entity_by_code[code] = eid
            new_entity_by_name[norm_name(name)] = eid
            entity_names[eid] = name
            insert(conn, "entities", {
                "entity_id": eid, "name": name, "name_en": "", "entity_type": "listed",
                "ownership": "上市公司", "country": "中国", "industry": clean_text(col(rec, "行业")),
                "ticker": code, "website": "", "profile": "已核验出海动态；邮箱台账 2026-12-08",
                "stage": "S0", "stage_label": STAGE_LABEL["S0"], "heat": 0,
                "is_target": 1, "is_group": 0, "source_dataset": "outbound_email_ledger",
                "evidence_id": evidence_id, "meta_json": "{}", "created_at": utc_now(),
            })
        else:
            entity_names.setdefault(eid, name)
            if eid in group_ids.values() and code:
                conn.execute("UPDATE entities SET ticker=COALESCE(NULLIF(ticker,''),?) WHERE entity_id=?", (code, eid))
            elif eid not in group_ids.values():
                conn.execute("UPDATE entities SET ticker=COALESCE(NULLIF(ticker,''),?), industry=COALESCE(NULLIF(industry,''),?) WHERE entity_id=?",
                             (code, clean_text(col(rec, "行业")), eid))
        contact_id = stable_id("c", eid, email, clean_text(col(rec, "邮箱类型")), length=10)
        insert(conn, "contacts", {
            "contact_id": contact_id, "entity_id": eid, "company_name": name,
            "person_name": "", "email": email, "email_type": clean_text(col(rec, "邮箱类型")),
            "role": clean_text(col(rec, "邮箱类型")), "source": clean_text(col(rec, "来源（文件/渠道）")),
            "source_url": clean_text(col(rec, "来源URL")), "confidence": clean_text(col(rec, "置信度")),
            "collected_at": clean_text(col(rec, "采集日期")), "phone": _extract_phone(col(rec, "备注")),
            "website": "", "notes": clean_text(col(rec, "备注")), "evidence_id": evidence_id,
        })
        contact_rows += 1
        dynamic_groups.setdefault(eid, []).append({**rec, "_evidence_id": evidence_id, "_row": row_no})

    # One current-stage signal per company; duplicate "同上" rows are contacts,
    # not separate events.
    dynamic_count = 0
    for eid, rows in dynamic_groups.items():
        base = next((r for r in rows if not clean_text(r.get("出海动态摘要")).startswith("同上")), rows[0])
        summary = clean_text(base.get("出海动态摘要"))
        if not summary:
            continue
        stage, label, _ = infer_stage(summary)
        amount_text = extract_amount_text(summary)
        low, high, cur = parse_amount_usd(summary)
        dates = [parse_date(r.get("动态日期")) for r in rows]
        dates = [d for d in dates if d]
        countries = infer_countries(summary)
        evidence_id = writer.add(
            "outbound_email_ledger", source_file=src_email["path"], sheet="邮箱台账",
            row_no=base.get("_row"), captured_at=src_email["captured_at"], reliability="高",
            excerpt=f"{base.get('公司名称')} · {summary[:220]}",
            raw=[{k: v for k, v in r.items() if not k.startswith("_")} for r in rows],
        )
        insert(conn, "signals", {
            "signal_id": stable_id("sig", eid, base.get("证券代码"), "dynamic", length=14),
            "entity_id": eid, "entity_name": clean_text(base.get("公司名称")),
            "signal_type": "overseas_dynamic", "title": summary[:92],
            "summary": summary, "country": "、".join(countries[:6]) or "多国/待核",
            "sector": clean_text(base.get("行业")), "stage": stage, "stage_label": label,
            "event_date": max(dates) if dates else None, "detected_at": CAPTURE_TIME,
            "amount_text": amount_text or "",
            "amount_usd_low": low, "amount_usd_high": high,
            "is_estimate": 1 if low is not None else 0,
            "confidence": "高", "source": "出海企业邮箱台账",
            "source_url": clean_text(base.get("来源URL")), "evidence_id": evidence_id,
            "raw_json": json.dumps(base, ensure_ascii=False, default=str),
        })
        dynamic_count += 1

    # Pending rows are kept, never silently dropped.
    pending = 0
    if "待核清单" in wb.sheetnames:
        for row_no, rec, raw in sheet_records(wb["待核清单"], header_row=1):
            pending += 1
            insert(conn, "quarantine", {
                "quarantine_id": stable_id("q", "email", row_no, length=10),
                "dataset_id": "outbound_email_ledger", "source_sheet": "待核清单", "source_row": row_no,
                "reason": "待核：尚未从一手披露核实公开商务邮箱",
                "raw_json": json.dumps(rec, ensure_ascii=False, default=str), "created_at": utc_now(),
            })
    wb.close()

    # Derive stage / heat / needs per entity ---------------------------------
    all_entities = conn.execute("SELECT entity_id,name FROM entities").fetchall()
    conf_rank = {"高": 3, "中": 2, "低": 1}
    for r in all_entities:
        eid = r["entity_id"]
        sig_rows = conn.execute("SELECT * FROM signals WHERE entity_id=?", (eid,)).fetchall()
        if not sig_rows:
            continue
        best = max(sig_rows, key=lambda x: STAGE_ORDER.get(x["stage"], 0))
        stage = best["stage"]
        confidence = max((x["confidence"] or "低" for x in sig_rows), key=lambda c: conf_rank.get(c[:1], 0))
        low_vals = [x["amount_usd_low"] for x in sig_rows if x["amount_usd_low"] is not None]
        high_vals = [x["amount_usd_high"] for x in sig_rows if x["amount_usd_high"] is not None]
        amount_low = sum(low_vals) if low_vals else None
        amount_high = sum(high_vals) if high_vals else None
        if eid in existing_needs:
            needs = existing_needs[eid]
        else:
            ind = conn.execute("SELECT industry FROM entities WHERE entity_id=?", (eid,)).fetchone()["industry"]
            needs = build_needs(ind, stage, amount_low, amount_high, confidence)
        for n in needs:
            insert(conn, "needs", {
                "entity_id": eid, "product_line": n["product_line"], "label": n["label"],
                "strength": n["strength"], "est_low_usd": n.get("est_low_usd"),
                "est_high_usd": n.get("est_high_usd"), "basis": n.get("basis"),
                "is_estimate": n.get("is_estimate", 1), "confidence": n.get("confidence"),
            })
        heat = entity_heat(needs, stage, amount_high, confidence)
        conn.execute(
            "UPDATE entities SET stage=?,stage_label=?,heat=? WHERE entity_id=?",
            (stage, stage_label(stage), heat, eid),
        )
        # A slightly richer profile after evidence is available.
        row = conn.execute("SELECT name,is_group,industry,ownership FROM entities WHERE entity_id=?", (eid,)).fetchone()
        if row["is_group"]:
            countries = sorted({(x["country"] or "") for x in sig_rows if x["country"]})
            profile = "%s · %s；海外项目/动态 %d 条；覆盖 %s" % (
                row["ownership"] or "企业", row["industry"] or "多板块", len(sig_rows),
                "、".join(c for c in countries[:5] if c) or "待核",
            )
        else:
            profile = "上市公司 · %s；%s；当前进度：%s" % (
                row["industry"] or "行业待细分", "已核验公开披露", stage_label(stage),
            )
        conn.execute("UPDATE entities SET profile=? WHERE entity_id=?", (profile, eid))

    stats_entities = {
        "rows": len(entities_data.get("entities", [])),
        "entities_total": conn.execute("SELECT COUNT(*) FROM entities").fetchone()[0],
        "groups": conn.execute("SELECT COUNT(*) FROM entities WHERE is_group=1").fetchone()[0],
        "outbound_companies": len(dynamic_groups),
        "signals": conn.execute("SELECT COUNT(*) FROM signals").fetchone()[0],
        "needs": conn.execute("SELECT COUNT(*) FROM needs").fetchone()[0],
    }
    stats_email = {
        "rows": contact_rows,
        "companies": len(dynamic_groups),
        "signals": dynamic_count,
        "pending": pending,
        "contacts": contact_rows,
    }
    seal_dataset(conn, writer, "existing_entities", stats_entities)
    seal_dataset(conn, writer, "outbound_email_ledger", stats_email)
    return {"existing_entities": stats_entities, "outbound_email_ledger": stats_email}
