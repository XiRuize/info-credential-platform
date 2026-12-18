# -*- coding: utf-8 -*-
from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Any, Iterator

from 数据分析模块.core.config import CAPTURE_TIME, SOURCES
from 数据分析模块.core.db import insert
from 数据分析模块.core.normalize import clean_text, sha256_file


def source_meta(dataset_id: str) -> dict[str, Any]:
    return SOURCES[dataset_id]


def register_dataset(
    conn: sqlite3.Connection,
    dataset_id: str,
    *,
    rows: int,
    fields: list[str] | None = None,
    sheet: str = "",
    notes: str = "",
    sha256: str | None = None,
) -> None:
    src = source_meta(dataset_id)
    path = src["path"]
    if not os.path.exists(path):
        raise FileNotFoundError("Source not found for %s: %s" % (dataset_id, path))
    import json
    insert(conn, "datasets", {
        "dataset_id": dataset_id,
        "name": src["name"],
        "kind": src["kind"],
        "path": path,
        "sheet": sheet,
        "rows": rows,
        "fields_json": json.dumps(fields or [], ensure_ascii=False),
        "captured_at": src.get("captured_at") or CAPTURE_TIME,
        "as_of": src.get("as_of"),
        "sha256": sha256 or (sha256_file(path) if os.path.isfile(path) else ""),
        "confidence": src.get("confidence"),
        "integration_mode": src.get("integration_mode"),
        "notes": notes,
    })


def sheet_records(ws: Any, header_row: int = 1) -> Iterator[tuple[int, dict[str, Any], tuple[Any, ...]]]:
    """Yield (row_no, record, raw_values) for a worksheet.

    Header cells are stripped of BOM/whitespace. Empty rows are skipped.
    """
    it = ws.iter_rows(min_row=header_row, values_only=True)
    try:
        header = [clean_text(v) for v in next(it)]
    except StopIteration:
        return
    for i, row in enumerate(it, start=header_row + 1):
        if not any(v not in (None, "") for v in row):
            continue
        rec = {}
        for idx, name in enumerate(header):
            if not name:
                continue
            rec[name] = row[idx] if idx < len(row) else None
        yield i, rec, row


def col(rec: dict[str, Any], *names: str, default: Any = "") -> Any:
    for name in names:
        if name in rec:
            return rec[name]
    return default


def headers_of(ws: Any, header_row: int = 1) -> list[str]:
    for row in ws.iter_rows(min_row=header_row, max_row=header_row, values_only=True):
        return [clean_text(v) for v in row]
    return []


def local_name(path: str) -> str:
    return Path(path).name
