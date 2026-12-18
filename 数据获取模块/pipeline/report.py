# -*- coding: utf-8 -*-
"""运行摘要：``数据存储模块/exports/runs/<YYYY-MM-DD>.json``。

一次每日运行只写一个文件，按天累积；每条记录带``dataset_id``、新增/重复行数、
失败数、耗时、落盘路径与 records 摘要，便于「今天到底更新了什么」一眼回放。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from 数据分析模块.core.config import PLATFORM_DIR

from .httpc import now_iso
from .spec import records_path

RUNS_DIR = PLATFORM_DIR / "exports" / "runs"


def run_path(day: str | None = None) -> Path:
    return RUNS_DIR / f"{day or now_iso()[:10]}.json"


def load(day: str | None = None) -> dict[str, Any]:
    path = run_path(day)
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            pass
    return {"date": path.stem, "updated_at": None, "sources": {}, "stages": {}}


def save(data: dict[str, Any], day: str | None = None) -> Path:
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    path = run_path(day or data.get("date"))
    data["updated_at"] = now_iso()
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return path


def record_source(result: dict[str, Any], day: str | None = None) -> dict[str, Any]:
    """把一次单源运行并入当天运行摘要。"""
    data = load(day)
    sid = result.get("source_id", "?")
    result = dict(result)
    result["records_path"] = str(records_path(result.get("dataset_id", ""))).replace("\\", "/")
    data.setdefault("sources", {})[sid] = result
    data["updated_at"] = now_iso()
    save(data, day or data.get("date"))
    return data


def record_stage(name: str, payload: dict[str, Any], day: str | None = None) -> dict[str, Any]:
    data = load(day)
    data.setdefault("stages", {})[name] = {**payload, "at": now_iso()}
    save(data, day or data.get("date"))
    return data


def totals(data: dict[str, Any]) -> dict[str, int]:
    srcs = data.get("sources") or {}
    return {
        "sources": len(srcs),
        "rows_new": sum(int(v.get("rows_new") or 0) for v in srcs.values()),
        "failed_sources": sum(1 for v in srcs.values() if v.get("status") in ("failed", "partial")),
        "failed_records": sum(int(v.get("failed") or 0) for v in srcs.values()),
    }


def render(data: dict[str, Any]) -> str:
    t = totals(data)
    lines = [f"运行日期 {data.get('date')} · 源 {t['sources']} 个 · 新增 {t['rows_new']} 行 · "
             f"异常源 {t['failed_sources']} 个 · 失败记录 {t['failed_records']} 条"]
    lines.append(f"{'源':16s}{'状态':8s}{'新增':>8s}{'累计':>10s}{'失败':>6s}{'耗时(s)':>9s}")
    for sid, r in sorted((data.get("sources") or {}).items()):
        lines.append(f"{sid:16s}{str(r.get('status')):8s}{int(r.get('rows_new') or 0):8d}"
                     f"{int(r.get('rows_total') or 0):10d}{int(r.get('failed') or 0):6d}"
                     f"{float(r.get('duration_s') or 0):9.1f}")
    for name, st in (data.get("stages") or {}).items():
        lines.append(f"[{name}] " + json.dumps(st, ensure_ascii=False)[:200])
    return "\n".join(lines)