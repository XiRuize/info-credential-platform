# -*- coding: utf-8 -*-
from __future__ import annotations

import glob
import json
import os
import sqlite3
from typing import Any

from 数据分析模块.core.config import FUTURE, SOURCES
from 数据分析模块.core.db import insert
from 数据分析模块.core.evidence import EvidenceWriter, seal_dataset
from 数据分析模块.core.normalize import clean_text, sha256_file
from .common import register_dataset, source_meta


def ingest_qrg(conn: sqlite3.Connection, writer: EvidenceWriter) -> dict[str, Any]:
    src = source_meta("qrg_governance")
    path = src["path"]
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    register_dataset(conn, "qrg_governance", rows=len(data.get("datasets", [])),
                     sheet="datasets.json", fields=["id", "path", "status", "coverage", "lineage", "gaps"],
                     notes="只读接入 QRG 的数据集登记；物理文件与 spec 口径仍以外部治理库为准")
    for sid, s in (data.get("sources") or {}).items():
        insert(conn, "research_sources", {
            "source_id": clean_text(sid), "name": clean_text(s.get("name")),
            "source_type": clean_text(s.get("type")), "tier": clean_text(s.get("tier")),
            "status": clean_text(s.get("status")), "status_reason": clean_text(s.get("status_reason"))[:1000],
            "coverage": clean_text(s.get("coverage"))[:1000], "upstream": clean_text(s.get("upstream")),
        })
    for d in data.get("datasets", []):
        cov = d.get("coverage") or {}
        lineage = d.get("lineage") or []
        source_id = ""
        if lineage:
            source_id = clean_text(lineage[0].get("source_id"))
        insert(conn, "research_datasets", {
            "dataset_id": clean_text(d.get("id")),
            "path": clean_text(d.get("path")),
            "format": clean_text(d.get("format")),
            "kind": clean_text(d.get("kind")),
            "frequency": clean_text(d.get("frequency")),
            "status": clean_text(d.get("status")),
            "status_reason": clean_text(d.get("status_reason"))[:800],
            "coverage_start": clean_text(cov.get("start")),
            "coverage_end": clean_text(cov.get("end")),
            "note": clean_text(d.get("note"))[:1500],
            "source_id": source_id,
            "caliber_json": json.dumps(d.get("caliber") or {}, ensure_ascii=False),
            "gaps_count": len(d.get("gaps") or []),
            "consumers_count": len(d.get("consumers") or []),
        })
    # The registry file itself is one high-value evidence object.
    evidence_id = writer.add(
        "qrg_governance", source_file=path, sheet="datasets.json", row_no=None,
        captured_at=src["captured_at"], reliability="治理登记",
        excerpt="QRG datasets.json · %d datasets / %d sources" % (len(data.get("datasets", [])), len(data.get("sources") or {})),
        raw={"schema_version": data.get("schema_version"), "spec_version": data.get("spec_version"),
             "generated_at": data.get("generated_at"), "sources": list((data.get("sources") or {}).keys()),
             "dataset_count": len(data.get("datasets", []))},
    )
    # Research runs ---------------------------------------------------------
    run_root = FUTURE / "量化研究" / "research"
    runs = 0
    seen: set[str] = set()
    for root, dirs, files in os.walk(run_root):
        dirs[:] = [d for d in dirs if d not in {".git", ".venv", "__pycache__", "node_modules"}]
        if "run.json" not in files:
            continue
        fp = os.path.join(root, "run.json")
        try:
            with open(fp, encoding="utf-8") as fh:
                r = json.load(fh)
        except Exception:
            continue
        run_id = clean_text(r.get("run_id")) or "run_" + sha256_file(fp)[:10]
        if run_id in seen:
            run_id = run_id + "_" + sha256_file(fp)[:5]
        seen.add(run_id)
        verdict = r.get("verdict") or {}
        if not isinstance(verdict, dict):
            verdict = {"code": clean_text(verdict)}
        insert(conn, "research_runs", {
            "run_id": run_id,
            "title": clean_text(r.get("title"))[:1000],
            "family": clean_text(r.get("family")) or os.path.basename(os.path.dirname(os.path.dirname(root))),
            "created_at": clean_text(r.get("created_at")),
            "mode": clean_text(r.get("mode")),
            "verdict_code": clean_text(verdict.get("code")),
            "verdict_note": clean_text(verdict.get("note") or r.get("headline"))[:1200],
            "schema_name": clean_text(r.get("schema") or r.get("schema_version")),
            "path": os.path.relpath(fp, run_root),
        })
        runs += 1
    stats = {
        "rows": len(data.get("datasets", [])),
        "datasets": len(data.get("datasets", [])),
        "sources": len(data.get("sources") or {}),
        "runs": runs,
    }
    seal_dataset(conn, writer, "qrg_governance", stats)
    return stats


def ingest_valuesight(conn: sqlite3.Connection, writer: EvidenceWriter) -> dict[str, Any]:
    src = source_meta("valuesight")
    base = src["path"]
    index_path = os.path.join(base, "agents", "index.json")
    with open(index_path, encoding="utf-8") as fh:
        index = json.load(fh)
    systems = index.get("systems", [])
    domains = 0
    agents = 0
    runnable = False
    for s in systems:
        runnable = runnable or bool(s.get("runnable"))
        domains += len(s.get("domains") or [])
        for d in s.get("domains") or []:
            agents += len(d.get("agents") or [])
    prompt_files = 0
    for root, dirs, files in os.walk(os.path.join(base, "agents", "systems")):
        prompt_files += sum(1 for f in files if f.endswith(".md"))
    register_dataset(conn, "valuesight", rows=agents, sheet="agents/index.json + eval/fixtures",
                     fields=["system", "domains", "agents", "card", "verdict"],
                     notes="提示词体系与样例结论卡接入；样例为演示数据，不构成投资建议")
    card_glob = os.path.join(base, "eval", "fixtures", "*", "*", "card.json")
    cards = sorted(glob.glob(card_glob))
    artifact_count = 0
    for fp in cards:
        try:
            with open(fp, encoding="utf-8") as fh:
                card = json.load(fh)
        except Exception:
            continue
        target = card.get("target") or {}
        sources = []
        for c in card.get("conclusions") or []:
            sources.extend(c.get("sources") or [])
        unique_urls = {x.get("url") for x in sources if isinstance(x, dict) and x.get("url")}
        evidence_id = writer.add(
            "valuesight", source_file=fp, sheet="card.json", row_no=None,
            captured_at=src["captured_at"], reliability="样例",
            excerpt=clean_text(card.get("verdict"))[:400], raw=card,
        )
        artifact_id = clean_text(card.get("unit")) or os.path.basename(os.path.dirname(fp))
        if artifact_id in ("", "."):
            artifact_id = os.path.basename(os.path.dirname(fp))
        # unit is shared across cards; add module dir for uniqueness
        module = os.path.basename(os.path.dirname(fp))
        artifact_id = module
        insert(conn, "analysis_artifacts", {
            "artifact_id": artifact_id,
            "tool_id": "valuesight",
            "label": clean_text(card.get("label")),
            "target": "%s %s" % (clean_text(target.get("name")), clean_text(target.get("code"))),
            "period": clean_text(card.get("period")),
            "verdict": clean_text(card.get("verdict"))[:1200],
            "confidence": "样例（非实时）",
            "sources_count": len(unique_urls),
            "path": os.path.relpath(fp, base),
            "card_json": json.dumps(card, ensure_ascii=False),
        })
        artifact_count += 1
    stats = {
        "rows": artifact_count,
        "systems": len(systems),
        "domains": domains,
        "agents": agents,
        "prompt_files": prompt_files,
        "sample_cards": artifact_count,
        "runnable": runnable,
    }
    seal_dataset(conn, writer, "valuesight", stats)
    return stats


def ingest_browser_tool(conn: sqlite3.Connection, writer: EvidenceWriter) -> dict[str, Any]:
    src = source_meta("browser_tool")
    base = src["path"]
    pkg_path = os.path.join(base, "package.json")
    version = "unknown"
    if os.path.exists(pkg_path):
        try:
            with open(pkg_path, encoding="utf-8") as fh:
                version = json.load(fh).get("version", "unknown")
        except Exception:
            pass
    readme_path = os.path.join(base, "README.md")
    tool_count = 18
    if os.path.exists(readme_path):
        text = open(readme_path, encoding="utf-8").read()
        import re
        m = re.search(r"工具面（(\d+)\s*个）", text)
        if m:
            tool_count = int(m.group(1))
    register_dataset(conn, "browser_tool", rows=tool_count, sheet="package.json + README.md",
                     fields=["version", "tools", "ladder", "capture"],
                     notes="运行时采集能力；不纳入离线数据快照，仅登记能力与版本")
    evidence_id = writer.add(
        "browser_tool", source_file=readme_path, sheet="README.md", row_no=None,
        captured_at=src["captured_at"], reliability="工具文档",
        excerpt="dsh-browser-tool v%s · %d tools" % (version, tool_count),
        raw={"version": version, "tools": tool_count},
    )
    stats = {"rows": tool_count, "tools": tool_count, "version": version, "mode": "runtime"}
    seal_dataset(conn, writer, "browser_tool", stats)
    return stats
