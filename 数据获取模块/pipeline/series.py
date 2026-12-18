# -*- coding: utf-8 -*-
"""聚合序列的证据粒度（对「一记录一证据」的补充规则）。

为什么需要单独一层
------------------
分地区跨境收付/结售汇这类**官方统计序列**，一条记录只是「某地区、某月、某项目、一个数」，
本身没有独立叙事价值。若按 15 万条记录逐条落证据，06 库会从 60 MB 涨到 200 MB 以上、
构建翻几倍，而审计价值并没有提高——真正要能回放的是**整条序列**：

    北京·收入·1.经常账户 2020-01 … 2026-11（83 期）

所以本模块把记录折叠成「序列」，一条序列 = 一条证据，raw_json 里带
每期的 `(period, value, 单元格引用)` 与所属文件的 sha256，
既能一条 SQL 查序列、又能顺着 cell 回到 xlsx 原件。

排序口径：`YYYY-MM` 按年月升序，`YYYY-CUM`（年度累计）排在同年月份之后并标 `cumulative=True`，
避免「年度累计」被误当成最新月份。
"""
from __future__ import annotations

import re
from typing import Any, Iterable

from 数据分析模块.core.normalize import canonical_json

PERIOD_RE = re.compile(r"^(\d{4})-(\d{2})$")
DAY_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
YM_RE = re.compile(r"^(\d{4})M(\d{2})$")
CUM_RE = re.compile(r"^(\d{4})-CUM$")


def period_sort_key(period: str) -> tuple[int, int, int]:
    """兼容四种期间格式：YYYY-MM / YYYY-MM-DD（日度）/ YYYYMmm（Pink Sheet）/ YYYY-CUM。"""
    p = period or ""
    m = DAY_RE.match(p)
    if m:
        return int(m.group(1)), int(m.group(2)), int(m.group(3))
    m = PERIOD_RE.match(p)
    if m:
        return int(m.group(1)), int(m.group(2)), 0
    m = YM_RE.match(p)
    if m:
        return int(m.group(1)), int(m.group(2)), 0
    m = CUM_RE.match(p)
    if m:
        return int(m.group(1)), 13, 0          # 同年 12 月之后
    return 9999, 99, 99


def build_series(records: Iterable[dict], *, dataset_id: str,
                 key_fields: tuple[str, ...] = ("region", "section", "item")) -> list[dict[str, Any]]:
    """把记录折叠成序列。

    返回按 key 排序的序列列表，每条::

        {"dataset_id", "keys": {...}, "region_raw", "unit",
         "points": [{"period", "value", "ref"}...],
         "files": {file: sha256}, "source_url", "captured_at", "title"}
    """
    series: dict[tuple[str, ...], dict[str, Any]] = {}
    for rec in records:
        f = rec.get("fields") or {}
        key = tuple(str(f.get(k) or "").strip() for k in key_fields)
        if not all(key):
            continue
        period = str(f.get("period") or "").strip()
        if not period:
            continue
        s = series.get(key)
        if s is None:
            s = series[key] = {
                "dataset_id": dataset_id,
                "keys": dict(zip(key_fields, key)),
                "region_raw": f.get("region_raw") or "",
                "unit": f.get("unit") or "",
                "source_url": rec.get("source_url") or "",
                "captured_at": rec.get("captured_at") or "",
                "title": rec.get("title") or "",
                "files": {},
                "points": [],
            }
        ref = str(rec.get("raw_ref") or "")
        cell = ref.split("#", 1)[1] if "#" in ref else ref
        s["points"].append({"period": period, "value": f.get("value"), "ref": cell})
        sha = rec.get("raw_sha256") or ""
        fname = ref.split("#", 1)[0].split("/")[-1] if "#" in ref else ""
        if fname and sha:
            s["files"][fname] = sha

    out: list[dict[str, Any]] = []
    for key in sorted(series):
        s = series[key]
        # 同期重复（不同 sheet 重叠）以最后一次为准，再按报告期排序
        dedup: dict[str, dict[str, Any]] = {}
        for p in s["points"]:
            dedup[p["period"]] = p
        s["points"] = sorted(dedup.values(), key=lambda p: period_sort_key(p["period"]))
        if not s["points"]:
            continue
        s["start"] = s["points"][0]["period"]
        s["end"] = s["points"][-1]["period"]
        s["count"] = len(s["points"])
        out.append(s)
    return out


def evidence_payload(s: dict[str, Any]) -> dict[str, Any]:
    """序列 → 证据 raw_json（紧凑：点用数组，文件 sha 单列一次）。"""
    return {
        "dataset_id": s["dataset_id"],
        "keys": s["keys"],
        "region_raw": s["region_raw"],
        "unit": s["unit"],
        "period": {"start": s["start"], "end": s["end"], "n": s["count"]},
        "points": [[p["period"], p["value"], p["ref"]] for p in s["points"]],
        "files": s["files"],
    }


def excerpt(s: dict[str, Any]) -> str:
    k = s["keys"]
    return (f"{k.get('region', '')} {k.get('section', '')} {k.get('item', '')} "
            f"{s['count']} 期 {s['start']}~{s['end']}")


# ---------------------------------------------------------------- 序列摘要证据（大体量序列）
# 2026-12-17 新增：A 交付的宏观/物流时间序列（汇率中间价 4.7 万行、大宗商品 5 万行、卡口日度
# 8.1 万行…）若把每个点都塞进证据 raw_json，06 库会再涨几十 MB 而审计价值不变。
# 改用「序列摘要」：一条序列 = 一条证据，raw_json 记 期数 / 起止 / 摘要哈希 / 首尾 3 期样本；
# 摘要哈希 = sha256(canonical_json([[period, *values], ...]))，任何人都能用 records.jsonl 重算比对
# （pipeline verify 每次都会复算）。

def series_digest(points: list[list[Any]]) -> str:
    """points: 已按 period 排序的 ``[period, *values]`` 列表 → sha256。"""
    import hashlib

    raw = canonical_json(points)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def build_digest_series(records: Iterable[dict], *, dataset_id: str,
                        key_fields: tuple[str, ...], period_field: str,
                        value_fields: tuple[str, ...] | None = None) -> list[dict[str, Any]]:
    """把 A 格式记录（``fields``）按 key_fields 折叠为「摘要序列」。

    ``value_fields`` 为空时，点的值取整条 ``fields``（规范化 JSON 排序后进摘要）。
    返回按 key 排序的列表，每条含 keys/n/start/end/digest/head/tail/files/source_url。
    """
    groups: dict[tuple[str, ...], dict[str, Any]] = {}
    for rec in records:
        f = rec.get("fields") or {}
        key = tuple(str(f.get(k) if f.get(k) is not None else "") for k in key_fields)
        if not all(key):
            continue
        period = str(f.get(period_field) or "").strip()
        if not period:
            continue
        g = groups.get(key)
        if g is None:
            g = groups[key] = {"dataset_id": dataset_id,
                               "keys": dict(zip(key_fields, key)),
                               "source_url": rec.get("source_url") or "",
                               "captured_at": rec.get("captured_at") or "",
                               "files": {}, "rows": {}}
        if value_fields:
            vals = [f.get(v) for v in value_fields]
        else:
            vals = [f]
        ref = str(rec.get("raw_ref") or "")
        cell = ref.split("#", 1)[1] if "#" in ref else ref
        g["rows"][period] = {"vals": vals, "ref": cell}
        sha = rec.get("raw_sha256") or ""
        fname = ref.split("#", 1)[0].split("/")[-1] if "#" in ref else ""
        if fname and sha:
            g["files"][fname] = sha

    out: list[dict[str, Any]] = []
    for key in sorted(groups):
        g = groups[key]
        periods = sorted(g["rows"], key=period_sort_key)
        if not periods:
            continue
        points = [[p, *g["rows"][p]["vals"]] for p in periods]
        g["n"] = len(points)
        g["start"], g["end"] = periods[0], periods[-1]
        g["digest"] = series_digest(points)
        g["head"] = [[p, *g["rows"][p]["vals"], g["rows"][p]["ref"]] for p in periods[:3]]
        g["tail"] = [[p, *g["rows"][p]["vals"], g["rows"][p]["ref"]] for p in periods[-3:]]
        g.pop("rows", None)
        out.append(g)
    return out


def digest_payload(s: dict[str, Any]) -> dict[str, Any]:
    """摘要序列 → 证据 raw_json（不含全量点，只有摘要 + 首尾样本）。"""
    return {
        "dataset_id": s["dataset_id"],
        "keys": s["keys"],
        "period": {"start": s["start"], "end": s["end"], "n": s["n"]},
        "digest": s["digest"],
        "head": s["head"],
        "tail": s["tail"],
        "files": s["files"],
    }


def digest_excerpt(s: dict[str, Any]) -> str:
    k = s["keys"]
    label = "·".join(v for v in k.values() if v)
    return f"{label} {s['n']} 期 {s['start']}~{s['end']} digest={s['digest'][:12]}"