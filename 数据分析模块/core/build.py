# -*- coding: utf-8 -*-
from __future__ import annotations

import json
import os
import sqlite3
import time
from datetime import datetime
from typing import Any

from . import __version__
from . import demand as demand_mod
from . import entity as entity_mod
from . import progress as progress_mod
from . import registry
from .config import (ANN_CACHE, AS_OF, CAPTURE_TIME, DB_PATH, EXPORT_DIR, LEGACY_DIR,
                     LIVE_SWITCH, PLATFORM_DIR, SNAPSHOT_PATH, WEB_OUT)
from .db import counts, insert, reset_db, set_meta, utc_now
from .evidence import EvidenceWriter
from 数据获取模块.ingest import (announce, contacts, eu, gulf, jobs, mdb, products, research, targets,
                     tenders, tools, wealth)
from .needs import build_needs, entity_heat
from .normalize import clean_text, sha256_file, stable_id


def _add_gaps(conn: sqlite3.Connection) -> None:
    def add(gap_type: str, dataset_id: str, detail: str, affected: int, action: str) -> None:
        conn.execute(
            "INSERT OR REPLACE INTO data_gaps(gap_id,dataset_id,gap_type,detail,affected_rows,action) VALUES(?,?,?,?,?,?)",
            (stable_id("gap", dataset_id, gap_type, detail, length=10), dataset_id, gap_type, detail, affected, action),
        )

    no_email = int(conn.execute("SELECT COUNT(*) FROM a_share_companies WHERE COALESCE(email,'')=''").fetchone()[0])
    if no_email:
        add("missing_contact", "a_share_contacts",
            "A 股全量池中无公开商务邮箱的主体", no_email,
            "保持空值，不补猜；由客户经理走官网/公告二次核实")
    pending_email = int(conn.execute("SELECT COUNT(*) FROM quarantine WHERE dataset_id='outbound_email_ledger'").fetchone()[0])
    if pending_email:
        add("pending_verification", "outbound_email_ledger",
            "一手披露待核的出海主体（有动态、无已核邮箱）", pending_email,
            "进入待核清单，不作为已触达客户")
    pending_chamber = int(conn.execute("SELECT COUNT(*) FROM quarantine WHERE dataset_id='chamber_ledger'").fetchone()[0])
    if pending_chamber:
        add("pending_verification", "chamber_ledger",
            "商会/贸促会待核渠道（未列公开邮箱）", pending_chamber,
            "只作为人工拓展线索，不进入联系方式主数据")
    expired = int(conn.execute(
        "SELECT COUNT(*) FROM tenders WHERE status_group='active' AND due_state='expired'").fetchone()[0])
    if expired:
        add("freshness", "sovereign_tenders",
            "标为在招但截标日已早于数据基准日，可能已延期/已截标", expired,
            "优先复扫门户；在界面标注 due_state=expired，不作为热线索")
    no_due = int(conn.execute(
        "SELECT COUNT(*) FROM tenders WHERE status_group='active' AND (due_date IS NULL OR due_date='')").fetchone()[0])
    if no_due:
        add("missing_deadline", "sovereign_tenders",
            "在招标的中未披露可解析截标日", no_due,
            "保留为待核，不参与 30 天到期排序")
    duplicate = conn.execute(
        "SELECT payload_json FROM audit_events WHERE action='dataset.seal' AND object_id='sovereign_tenders'"
    ).fetchone()
    if duplicate:
        try:
            d = json.loads(duplicate["payload_json"])
            if d.get("duplicate_rows"):
                add("duplicate_rows", "sovereign_tenders",
                    "同一 (国别+标的编号+标题) 的重复行，已按状态择优", int(d["duplicate_rows"]),
                    "保留最优状态；原始行数计入 source_rows，避免重复计数")
        except Exception:
            pass

    # ---- v3 新增缺口：全部来自实测，不来自假设 ----
    blocked = [s for s in registry.SOURCES if s.status == "blocked"]
    for s in blocked:
        add("source_blocked", s.source_id,
            "%s 不可自动采集：%s" % (s.name, s.status_detail or "实测被拦截"),
            0, "登记为阻断；改人工/授权/采购通道，不在产品中伪造该维度数据")
    job_cov = jobs.coverage()
    add("source_blocked", "job_signals",
        "招聘通道 %d 条全部被 WAF/验证码/区域限制拦截：%s" % (
            job_cov["blocked"], "、".join(c["name"] for c in job_cov["channels"] if c["registry_status"] == "blocked")),
        0, "不绕过风控；以公告的境外主体设立/投产作落地深度代理，并预留授权 feed 接口")
    no_amount = int(conn.execute(
        "SELECT COUNT(*) FROM announcements WHERE is_overseas=1 AND COALESCE(amount_text,'')=''").fetchone()[0])
    if no_amount:
        add("missing_amount", "cninfo_ann",
            "出海相关公告标题未含可解析金额（金额多在 PDF 正文，需二级深读）", no_amount,
            "以条数计，不参与金额求和；需要金额时按 evidence 里的 pdf_url 做二级抽取")
    title_only = int(conn.execute("SELECT COUNT(*) FROM announcements").fetchone()[0])
    if title_only:
        add("field_depth", "cninfo_ann",
            "公告为标题级入库（%d 条），正文/金额未逐篇解析" % title_only, title_only,
            "PDF 全文抽取列为 P1；当前用标题+规则判定动作与阶段，口径在方法论文档中写明")
    derived_oe = int(conn.execute("SELECT COUNT(*) FROM overseas_entities WHERE grade='L2'").fetchone()[0])
    if derived_oe:
        add("derived_field", "overseas_entities",
            "境外主体为公告派生（工商库 gsxt 被 521 阻断）", derived_oe,
            "标注 grade=L2 与 basis；投标/授信前须以工商登记或客户提供文件核对")
    ted_open = int(conn.execute(
        "SELECT COUNT(*) FROM mdb_notices WHERE bank LIKE 'EU TED%' AND open_flag=1").fetchone()[0])
    ted_all = int(conn.execute(
        "SELECT COUNT(*) FROM mdb_notices WHERE bank LIKE 'EU TED%'").fetchone()[0])
    if ted_all:
        add("coverage_partial", "eu_ted",
            "TED 仅按 CPV 定向并取最近 40 天窗口的 %d 条（其中在招 %d 条），非欧盟采购全量；"
            "咨询/医疗/软件/运输设备类未纳入检索" % (ted_all, ted_open), ted_all,
            "机会池只用于方向判断；单项目投标仍需回到 TED 原件核对标段与资格条款")
    mdb_all = int(conn.execute("SELECT COUNT(*) FROM mdb_notices WHERE bank NOT LIKE 'EU TED%'").fetchone()[0])
    if mdb_all:
        open_n = int(conn.execute(
            "SELECT COUNT(*) FROM mdb_notices WHERE bank NOT LIKE 'EU TED%' AND open_flag=1").fetchone()[0])
        add("coverage_partial", "worldbank_proc",
            "世行/多边窗口内 %d 条，其中截标未到期 %d 条；ADB/AfDB/EBRD/UNGM 均为 403/超时，未纳入"
            % (mdb_all, open_n), mdb_all,
            "多边机构逐家适配；被 403 的机构登记在信源健康页，不伪造覆盖")


def _registry_rows(conn: sqlite3.Connection) -> dict[str, Any]:
    reg = registry
    # 采集成功优先于探针：POST-only 的接口用 GET 探针会 500，但它实际每天在跑通。
    # 只要本轮有落库行数，状态就是 live——证据是 crawl_runs / datasets 的行数，而不是一次 GET。
    collected = {
        "cninfo_ann": int(conn.execute("SELECT COUNT(*) FROM announcements WHERE source_id='cninfo_ann'").fetchone()[0]),
        "cninfo_hke": int(conn.execute("SELECT COUNT(*) FROM announcements WHERE source_id='cninfo_hke'").fetchone()[0]),
        "worldbank_proc": int(conn.execute("SELECT COUNT(*) FROM mdb_notices").fetchone()[0]),
        "gulf_portals": int(conn.execute("SELECT COUNT(*) FROM tenders").fetchone()[0]),
        "a_share_master": int(conn.execute("SELECT COUNT(*) FROM a_share_companies").fetchone()[0]),
        "wealth_map": int(conn.execute("SELECT COUNT(*) FROM wealth_people").fetchone()[0]),
        "chamber_ledger": int(conn.execute("SELECT COUNT(*) FROM chambers").fetchone()[0]),
        "cninfo_patent": int(conn.execute("SELECT COUNT(*) FROM patents").fetchone()[0]),
        "eu_ted": int(conn.execute("SELECT COUNT(*) FROM mdb_notices WHERE bank LIKE 'EU TED%'").fetchone()[0]),
    }
    for s in reg.SOURCES:
        rows_seen = collected.get(s.source_id, s.rows_seen)
        status = s.status
        detail = s.status_detail
        if rows_seen and s.access not in ("blocked",):
            status = "live"
            detail = "本轮入库 %s 条（以实际落库为准，非单次探针）" % format(rows_seen, ",")
        insert(conn, "source_registry", {
            "source_id": s.source_id, "name": s.name, "cls": s.cls, "grade": s.grade,
            "grade_label": reg.GRADE_LABEL.get(s.grade, ""), "grade_score": reg.GRADE_SCORE.get(s.grade, 0),
            "grade_reason": s.grade_reason, "access": s.access, "endpoint": s.endpoint,
            "status": status, "status_detail": detail, "freq": s.freq,
            "license": s.license, "note": s.note, "probe_http": s.probe_http,
            "probe_ms": s.probe_ms, "probe_at": s.probe_at, "rows_seen": rows_seen,
        })
    return reg.summary()


def _crawl_rows(conn: sqlite3.Connection, stats: dict[str, Any]) -> None:
    """Persist the acquisition batches that produced this build."""
    from 数据获取模块.ingest import announcements as ann_mod
    state = ann_mod.cache_state()
    conn.execute("DELETE FROM meta WHERE key='ann_cache_state'")
    conn.execute("INSERT INTO meta(key, value) VALUES('ann_cache_state', ?)",
                 (json.dumps(state, ensure_ascii=False),))
    for run in (state.get("last") and [state["last"]] or []):
        insert(conn, "crawl_runs", {
            "run_id": run.get("run_id") or stable_id("cr", "cninfo", AS_OF, length=12),
            "source_id": "cninfo_ann", "mode": run.get("mode", ""),
            "window_start": (run.get("window") or ["", ""])[0],
            "window_end": (run.get("window") or ["", ""])[1],
            "started_at": run.get("finished_at", ""), "finished_at": run.get("finished_at", ""),
            "status": "partial" if run.get("errors") else "ok",
            "requests": (run.get("fetcher") or {}).get("requests", 0) or run.get("pages", 0),
            "bytes": (run.get("fetcher") or {}).get("bytes", 0),
            "rows": run.get("cache_rows", 0), "new_rows": run.get("new_rows", 0),
            "http_codes": json.dumps((run.get("fetcher") or {}).get("http_codes", {}), ensure_ascii=False),
            "snapshots": str(PLATFORM_DIR / "raw" / "cninfo_ann"),
            "errors": json.dumps(run.get("errors", [])[:5], ensure_ascii=False),
            "detail_json": json.dumps({"per_column": run.get("per_column", {}),
                                       "truncated": run.get("truncated", []),
                                       "pages": run.get("pages", 0)}, ensure_ascii=False),
            "evidence_id": "",
        })
    # 世行批次：以本次构建为准记录
    wb = stats.get("worldbank_proc") or {}
    if wb.get("rows"):
        insert(conn, "crawl_runs", {
            "run_id": stable_id("cr", "worldbank", AS_OF, length=12), "source_id": "worldbank_proc",
            "mode": "watch_list", "window_start": AS_OF, "window_end": AS_OF,
            "started_at": utc_now(), "finished_at": utc_now(), "status": "ok",
            "requests": wb.get("requests", 0), "bytes": 0, "rows": wb["rows"], "new_rows": wb["rows"],
            "http_codes": "{}", "snapshots": str(PLATFORM_DIR / "raw" / "worldbank_proc"),
            "errors": "[]", "detail_json": json.dumps({"queries": wb.get("queries", 0)}, ensure_ascii=False),
            "evidence_id": "",
        })


def _ensure_needs(conn: sqlite3.Connection) -> int:
    """Give every announced entity a product-line matrix (idempotent)."""
    have = {r[0] for r in conn.execute("SELECT DISTINCT entity_id FROM needs")}
    made = 0
    for e in conn.execute("SELECT entity_id,name,industry,stage FROM entities "
                          "WHERE entity_id IN (SELECT DISTINCT entity_id FROM signals)"):
        if e["entity_id"] in have:
            continue
        amt = conn.execute("SELECT MAX(amount_usd_high) FROM signals WHERE entity_id=?",
                           (e["entity_id"],)).fetchone()[0]
        grade = conn.execute("SELECT source_grade FROM signals WHERE entity_id=? ORDER BY "
                             "CASE source_grade WHEN 'L1' THEN 1 ELSE 2 END LIMIT 1",
                             (e["entity_id"],)).fetchone()
        industry = clean_text(e["industry"]) or "综合"
        needs = build_needs(industry, e["stage"] or "S0", amt, amt,
                            "高" if (grade and grade[0] == "L1") else "中")
        for n in needs:
            insert(conn, "needs", {
                "entity_id": e["entity_id"], "product_line": n["product_line"],
                "label": n["label"], "strength": n["strength"],
                "est_low_usd": n["est_low_usd"], "est_high_usd": n["est_high_usd"],
                "basis": n["basis"], "is_estimate": 1, "confidence": n["confidence"],
                "evidence_id": "",
            })
        made += 1
    return made


def _rescore_heat(conn: sqlite3.Connection) -> None:
    for e in conn.execute("SELECT entity_id,stage FROM entities").fetchall():
        needs = [dict(r) for r in conn.execute("SELECT strength FROM needs WHERE entity_id=?",
                                               (e["entity_id"],))]
        amt = conn.execute("SELECT MAX(amount_usd_high) FROM signals WHERE entity_id=?",
                           (e["entity_id"],)).fetchone()[0]
        grade = conn.execute("SELECT source_grade FROM signals WHERE entity_id=? LIMIT 1",
                             (e["entity_id"],)).fetchone()
        stage = conn.execute("SELECT stage FROM entities WHERE entity_id=?", (e["entity_id"],)).fetchone()
        heat = entity_heat(needs, (stage[0] if stage else "S0") or "S0", amt,
                           "高" if (grade and grade[0] == "L1") else "中")
        conn.execute("UPDATE entities SET heat=? WHERE entity_id=?", (heat, e["entity_id"]))


def build(export: bool = True, verbose: bool = True, live: bool | None = None) -> dict[str, Any]:
    started = utc_now()
    t0 = time.time()
    live = LIVE_SWITCH if live is None else live
    conn = reset_db()
    writer = EvidenceWriter(conn)
    set_meta(conn, "platform", {
        "name": "出海罗盘 Global Reach Intelligence",
        "version": __version__,
        "as_of": AS_OF,
        "built_at": CAPTURE_TIME,
        "db": str(DB_PATH),
        "store": "SQLite (demo) / PostgreSQL (production)",
        "boundary": "仅存证与分发；不持资金、不发起支付、不替人判责。",
        "live_acquisition": bool(live),
    })
    stats: dict[str, Any] = {}
    if verbose:
        print("[1/9] 全球富豪 mapping ...", flush=True)
    stats["wealth_mapping"] = wealth.ingest(conn, writer)
    if verbose:
        print("[2/9] 中东主权招标扫描台账 ...", flush=True)
    stats["sovereign_tenders"] = tenders.ingest(conn, writer)
    if verbose:
        print("[3/9] A股全量池 + 商会邮箱 ...", flush=True)
    stats["contacts"] = contacts.ingest(conn, writer)
    if verbose:
        print("[4/9] 存量企业画像、阶段与需求映射 ...", flush=True)
    stats["targets"] = targets.ingest(conn, writer)
    if verbose:
        print("[5/9] 供给侧渠道 + 工具/研究登记 ...", flush=True)
    stats["existing_channels"] = products.ingest_channels(conn, writer)
    stats["gulf_sourcing"] = gulf.ingest(conn, writer)
    stats["qrg_governance"] = research.ingest_qrg(conn, writer)
    stats["valuesight"] = research.ingest_valuesight(conn, writer)
    stats["browser_tool"] = research.ingest_browser_tool(conn, writer)
    stats["tool_registry"] = tools.ingest(conn)

    if verbose:
        print("[6/9] 一手公告情报流（巨潮/港交所）+ 多边招标（世行）+ 欧盟采购（TED）...", flush=True)
    if live:
        stats["cninfo_ann"] = announce.ingest(conn, writer)
        try:
            stats["worldbank_proc"] = mdb.ingest(conn, writer)
        except Exception as e:  # noqa: BLE001 - 网络源失败不能让整库构建失败
            stats["worldbank_proc"] = {"rows": 0, "error": "%s: %s" % (type(e).__name__, str(e)[:160])}
        try:
            stats["eu_ted"] = eu.ingest(conn, writer)
        except Exception as e:  # noqa: BLE001
            stats["eu_ted"] = {"rows": 0, "error": "%s: %s" % (type(e).__name__, str(e)[:160])}
    else:
        stats["cninfo_ann"] = {"rows": 0, "skipped": "COMPASS_LIVE=0"}
        stats["worldbank_proc"] = {"rows": 0, "skipped": "COMPASS_LIVE=0"}
        stats["eu_ted"] = {"rows": 0, "skipped": "COMPASS_LIVE=0"}

    if verbose:
        print("[7/9] 实体解析 / 集团关系 / 风险评分 ...", flush=True)
    stats["entity"] = entity_mod.run(conn)

    if verbose:
        print("[8/9] 进度推断 / 分国别需求 ...", flush=True)
    stats["needs_backfilled"] = {"entities": _ensure_needs(conn)}
    stats["progress"] = progress_mod.infer(conn)
    stats["demand"] = demand_mod.build(conn)
    _rescore_heat(conn)
    entity_mod.refresh_entity_counters(conn)

    if verbose:
        print("[9/9] 信源注册 / 缺口 / 封存 ...", flush=True)
    stats["source_registry"] = _registry_rows(conn)
    stats["jobs"] = {"channels": jobs.coverage()["blocked"], "rows": 0}
    _crawl_rows(conn, stats)
    _add_gaps(conn)

    final_event = writer.append_audit(
        actor="compass-build",
        action="build.seal",
        object_type="platform",
        object_id="platform",
        payload={"version": __version__, "as_of": AS_OF, "counts": counts(conn),
                 "source_capture": CAPTURE_TIME},
    )
    set_meta(conn, "last_audit_event", final_event)
    chain = writer.verify_chain()
    if not chain["ok"]:
        raise RuntimeError("Evidence chain verification failed: %s" % chain["problems"])

    dataset_rows = [dict(r) for r in conn.execute("SELECT * FROM datasets ORDER BY dataset_id")]
    gaps = [dict(r) for r in conn.execute("SELECT * FROM data_gaps ORDER BY affected_rows DESC")]
    manifest = {
        "name": "出海罗盘 Global Reach Intelligence",
        "version": __version__,
        "as_of": AS_OF,
        "started_at": started,
        "finished_at": utc_now(),
        "duration_seconds": round(time.time() - t0, 2),
        "db": str(DB_PATH),
        "db_sha256": sha256_file(str(DB_PATH)) if DB_PATH.exists() else "",
        "counts": counts(conn),
        "datasets": [{k: v for k, v in d.items() if k not in {"fields_json"}} for d in dataset_rows],
        "data_gaps": gaps,
        "chain": chain,
        "module_stats": stats,
        "source_summary": registry.summary(),
    }
    conn.execute(
        "INSERT OR REPLACE INTO build_runs(run_id,started_at,finished_at,status,counts_json,manifest_json,db_sha256) "
        "VALUES(?,?,?,?,?,?,?)",
        ("build_" + datetime.now().strftime("%Y%m%d%H%M%S"), started, manifest["finished_at"], "success",
         json.dumps(manifest["counts"], ensure_ascii=False),
         json.dumps({k: manifest[k] for k in ("version", "as_of", "chain", "counts")}, ensure_ascii=False),
         manifest["db_sha256"]),
    )
    set_meta(conn, "counts", manifest["counts"])
    set_meta(conn, "chain", chain)
    conn.commit()

    LEGACY_DIR.mkdir(parents=True, exist_ok=True)
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    (LEGACY_DIR / "build_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    if export:
        from .snapshot import build_snapshot
        from .export_web import export_web
        snap = build_snapshot(conn, manifest)
        SNAPSHOT_PATH.write_text(json.dumps(snap, ensure_ascii=False, indent=1), encoding="utf-8")
        export_web(snap)
        if verbose:
            print("     snapshot + 前端模块/v3_legacy/compass.html written", flush=True)
    conn.commit()
    conn.close()
    if verbose:
        print(json.dumps({"counts": manifest["counts"], "chain_ok": chain["ok"],
                          "seconds": manifest["duration_seconds"]}, ensure_ascii=False, indent=2))
    return manifest


if __name__ == "__main__":
    build()