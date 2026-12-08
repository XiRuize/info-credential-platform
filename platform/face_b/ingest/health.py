"""信源健康表 —— 每轮调度顺手产出（借鉴 dataroom 数据源健康表口径）。

逐源：官方域名、处置级别、各状态计数、最近状态与原因、失败原因分类、处置结论。
失败原因分类口径：403/406 记 WAF、超时/连接失败记出口侧阻断——都**不等于站点失效**，
失败保留重试，换网络环境需重测。
"""

from __future__ import annotations

import json
import os
from typing import Any

from face_b.ingest.registry import classify_failure

__all__ = ["build_health_report", "render_markdown", "write_health_report"]

_RETRYABLE = ("failed", "attempt_failed")

def _new_row() -> dict[str, Any]:
    """每行独立 counts 字典——dict(_NEW_ROW) 是浅拷贝，会跨源共享计数（已踩过）。"""
    return {
        "official_domain": None, "handling": "未注册", "counts": {},
        "last_status": None, "last_detail": None, "last_failure_class": None,
        "raw_ok": 0, "disposition": "未运行",
    }


def build_health_report(scheduler: Any) -> dict[str, Any]:
    """从调度器的注册信息与 ingest_log 汇总健康表。只读，不改调度器状态。"""
    sources: dict[str, dict[str, Any]] = {}
    for sid, spec in scheduler.sources.items():
        entry = scheduler.registry.get(sid) if scheduler.registry is not None else None
        row = _new_row()
        if entry is not None:
            row["official_domain"] = entry.official_domain
            row["handling"] = entry.handling
        sources[sid] = row
    for e in scheduler.ingest_log:
        sid = e["source_id"]
        row = sources.setdefault(sid, _new_row())
        status = e["status"]
        row["counts"][status] = row["counts"].get(status, 0) + 1
        row["last_status"] = status
        row["last_detail"] = e["detail"]
        if status == "ok":
            row["raw_ok"] += 1
        elif status == "quarantined":
            row["last_failure_class"] = "probe_quarantined"
        elif status in _RETRYABLE:
            row["last_failure_class"] = classify_failure(e["detail"])

    for sid, row in sources.items():
        if row["handling"] == "external_blocked":
            row["disposition"] = "外部阻塞：只登记、不补数据"
        elif row["last_status"] == "quarantined":
            row["disposition"] = "探针未过进隔离区（原文保留，人工复核）"
        elif row["last_status"] in _RETRYABLE:
            row["disposition"] = f"失败保留重试（{row['last_failure_class']}，不等于站点失效）"
        elif row["last_status"] == "ok":
            row["disposition"] = "正常接入"
        elif row["last_status"] == "dedup":
            row["disposition"] = "正常（本窗口幂等跳过）"
        elif row["handling"] == "verify_individually":
            row["disposition"] = "仅逐条核验"
        elif row["handling"] == "未注册":
            row["disposition"] = "未注册（fail-closed 拒收）"
        else:
            row["disposition"] = row["last_status"] or "未运行"
    return {"sources": sources, "ingest_log_size": len(scheduler.ingest_log)}


_STATUS_CN = {
    "ok": "接入成功", "dedup": "幂等跳过", "rate_limited": "控频顺延",
    "quarantined": "探针隔离", "blocked": "外部阻塞", "unregistered": "未注册拒收",
    "failed": "失败", "attempt_failed": "尝试失败",
}


def render_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# 信源健康表",
        "",
        f"> 生成口径：借鉴 dataroom 数据源健康表。403/406 记 WAF、超时/连接失败记出口侧阻断，"
        f"均**不等于站点失效**；失败保留重试，换网络环境需重测。调度日志 {report['ingest_log_size']} 条。",
        "",
        "| 信源 | 官方域名 | 处置级别 | 状态计数 | 最近状态 | 最近原因分类 | 处置结论 |",
        "|---|---|---|---|---|---|---|",
    ]
    for sid, row in report["sources"].items():
        counts = "、".join(f"{_STATUS_CN.get(k, k)}×{v}" for k, v in row["counts"].items()) or "—"
        lines.append(
            f"| {sid} | {row['official_domain'] or '—'} | {row['handling']} "
            f"| {counts} | {_STATUS_CN.get(row['last_status'], row['last_status'] or '—')} "
            f"| {row['last_failure_class'] or '—'} | {row['disposition']} |"
        )
    lines.append("")
    return "\n".join(lines)


def write_health_report(scheduler: Any, out_dir: str) -> tuple[str, str]:
    """写 md + json 两个产物，返回路径。"""
    os.makedirs(out_dir, exist_ok=True)
    report = build_health_report(scheduler)
    md_path = os.path.join(out_dir, "信源健康表.md")
    json_path = os.path.join(out_dir, "信源健康表.json")
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(render_markdown(report))
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    return md_path, json_path
