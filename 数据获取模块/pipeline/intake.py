# -*- coding: utf-8 -*-
"""intake：A 交付数据集（``数据存储模块/raw/ds_*``）的发现、校验与登记状态。

为什么需要这一层
----------------
数据扩展智能体 A 用统一纪律交付数据集（``records.jsonl`` + ``originals/`` +
``_manifest.json`` + ``_source.md``），但「A 说交付了」和「B 真的吃进去了」是两件事：

- A 可能改了 ``records.jsonl`` 却没重新登记 → 库里还是旧数；
- manifest 的 ``rows`` / ``dir_sha256`` 可能与磁盘不符 → 交付本身有问题；
- 新落一个 ``ds_*`` 目录但没人写 loader → 数据躺着没进 06/08 库。

本模块把这三件事变成可执行的检查（``scan()``）：

    status = integrated  已登记且 records.jsonl 摘要与库内一致
             changed     已登记，但 records.jsonl 摘要变了（A 更新了交付 → 需重建）
             unregistered 有 records.jsonl 但 06 库没有登记（新交付，尚未接入）
             invalid     manifest 与磁盘不符 / A 格式缺必备字段

CLI：``python -m 数据获取模块.pipeline intake [--json] [--strict]``
报告落：``数据存储模块/cache/intake_report.json``（机器可读，供主智能体/产品读取）。
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any, Iterable

from 数据分析模块.core.config import CACHE_DIR, DB_DIR, RAW_DIR

from .httpc import now_iso

REQUIRED_ENVELOPE = ("record_id", "dataset_id", "source_url", "captured_at", "raw_ref", "fields")
REPORT_PATH = CACHE_DIR / "intake_report.json"


def file_sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _iter_records(path: Path) -> Iterable[dict]:
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                continue


def _manifest_of(d: Path) -> tuple[dict, str]:
    for name in ("_manifest.json", "manifest.json"):
        p = d / name
        if p.exists():
            try:
                return json.loads(p.read_text(encoding="utf-8")), name
            except (OSError, json.JSONDecodeError):
                return {}, name
    return {}, ""


def _check_manifest(d: Path, manifest: dict, rows: int, records_sha: str) -> list[str]:
    """manifest ↔ 磁盘 的校验（兼容 A 的 ``files[]+dir_sha256`` 与 B 的 ``records_sha256``）。"""
    problems: list[str] = []
    if manifest.get("rows") is not None:
        try:
            if int(manifest["rows"]) != rows:
                problems.append(f"manifest rows={manifest['rows']} 与实际 {rows} 行不符")
        except (TypeError, ValueError):
            problems.append("manifest rows 非整数")
    if manifest.get("records_sha256") and manifest["records_sha256"] != records_sha:
        problems.append("records_sha256 与 records.jsonl 摘要不符")
    files = manifest.get("files")
    if isinstance(files, list) and files and all(isinstance(x, dict) and "sha256" in x and "path" in x
                                                 for x in files):
        for x in files[:2000]:
            p = d / x["path"]
            if not p.exists():
                problems.append(f"manifest 登记的原文不存在：{x['path']}")
            elif file_sha(p) != x["sha256"]:
                problems.append(f"原文 sha256 不符：{x['path']}")
        if len(files) <= 2000 and manifest.get("dir_sha256"):
            calc = hashlib.sha256(
                "".join(f["sha256"] for f in sorted(files, key=lambda v: v["path"])).encode("utf-8")
            ).hexdigest()
            if calc != manifest["dir_sha256"]:
                problems.append("dir_sha256 与 files[] 复算不符")
    return problems


def _check_envelope(first: dict) -> tuple[str, list[str]]:
    """A 格式（带 fields 信封）必备字段检查；B 自己的数据集或外部复用表跳过。"""
    if isinstance(first.get("fields"), dict) and first.get("record_id"):
        missing = [k for k in REQUIRED_ENVELOPE if k not in first]
        return "A", missing
    return "other", []


def _registered() -> dict[str, dict]:
    """读 06 库的 dataset 登记（只读；库不存在时返回空）。"""
    ev_db = DB_DIR / "06_evidence.sqlite3"
    if not ev_db.exists():
        return {}
    con = sqlite3.connect(f"file:///{ev_db.resolve().as_posix().lstrip('/')}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        return {r["dataset_id"]: dict(r) for r in con.execute("SELECT * FROM dataset")}
    except sqlite3.Error:
        return {}
    finally:
        con.close()


def scan(root: Path | str | None = None) -> dict[str, Any]:
    raw = Path(root or RAW_DIR)
    reg = _registered()
    datasets: list[dict[str, Any]] = []
    if raw.exists():
        for d in sorted(raw.iterdir()):
            records = d / "records.jsonl"
            if not d.is_dir() or not records.exists():
                continue
            manifest, manifest_name = _manifest_of(d)
            rows = 0
            first: dict = {}
            for rec in _iter_records(records):
                if not first:
                    first = rec
                rows += 1
            records_sha = file_sha(records)
            fmt, missing = _check_envelope(first)
            problems = _check_manifest(d, manifest, rows, records_sha)
            if fmt == "A" and missing:
                problems.append("A 格式缺少必备字段：" + ",".join(missing))
            m = reg.get(d.name)
            if problems:
                status = "invalid"
            elif m is None:
                status = "unregistered"
            elif (m.get("sha256") or "") != records_sha:
                status = "changed"
            else:
                status = "integrated"
            datasets.append({
                "dataset_id": d.name,
                "status": status,
                "rows": rows,
                "records_sha256": records_sha,
                "registered_rows": (m or {}).get("rows"),
                "registered_sha256": (m or {}).get("sha256"),
                "name": manifest.get("name") or (m or {}).get("name") or "",
                "kind": manifest.get("kind") or (m or {}).get("kind") or "",
                "confidence": manifest.get("confidence") or (m or {}).get("confidence") or "",
                "format": fmt,
                "manifest": manifest_name,
                "problems": problems,
            })
    summary = {"datasets": len(datasets)}
    for st in ("integrated", "changed", "unregistered", "invalid"):
        summary[st] = sum(1 for x in datasets if x["status"] == st)
    return {"generated_at": now_iso(), "raw_root": str(raw), "summary": summary,
            "datasets": datasets}


def write_report(rep: dict[str, Any] | None = None) -> Path:
    rep = rep or scan()
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    return REPORT_PATH


def render(rep: dict[str, Any]) -> str:
    s = rep["summary"]
    lines = [f"intake 扫描 {rep['generated_at']} · 数据集 {s['datasets']} 个："
             f"已入库 {s['integrated']} · 有更新 {s['changed']} · 未接入 {s['unregistered']} · 有问题 {s['invalid']}"]
    lines.append(f"{'dataset_id':38s}{'状态':13s}{'行数':>9s}  说明")
    for d in rep["datasets"]:
        note = "; ".join(d["problems"])[:90] if d["problems"] else (
            d["name"][:46] if d["status"] != "integrated" else "")
        lines.append(f"{d['dataset_id']:38s}{d['status']:13s}{d['rows']:9d}  {note}")
    return "\n".join(lines)


# ---------------------------------------------------------------- 序列摘要复算
def verify_digests() -> dict[str, Any]:
    """用 records.jsonl 逐条复算「摘要证据」的 digest，与 06 库证据行比对。

    摘要序列（汇率中间价/资金成本/美元利率/商品价格/卡口日度）的证据 raw_json 里只有
    ``digest`` 与首尾样本；这里独立重算一遍，确保「证据说摘要是什么，原始记录就必须是什么」。
    """
    from 数据存储模块.warehouse.build import CHAIN_SERIES_SPECS, dataset_records
    from 数据分析模块.core.config import DB_DIR as _DB
    from .series import build_digest_series

    ev_db = _DB / "06_evidence.sqlite3"
    if not ev_db.exists():
        return {"ok": False, "checked_series": 0, "mismatch": ["06_evidence.sqlite3 不存在"]}
    con = sqlite3.connect(f"file:///{ev_db.resolve().as_posix().lstrip('/')}?mode=ro", uri=True)
    mismatch: list[str] = []
    checked = 0
    try:
        for did, spec in CHAIN_SERIES_SPECS.items():
            records = list(dataset_records(did))
            series = build_digest_series(records, dataset_id=did,
                                         key_fields=spec["key_fields"],
                                         period_field=spec["period_field"],
                                         value_fields=spec["value_fields"])
            expect = {}
            for s in series:
                key = tuple(s["keys"][k] for k in spec["key_fields"])
                expect[key] = s["digest"]
            got = {}
            for (raw_json,) in con.execute(
                    "SELECT raw_json FROM evidence WHERE dataset_id=?", (did,)):
                try:
                    payload = json.loads(raw_json)
                    key = tuple(str(payload["keys"].get(k, "")) for k in spec["key_fields"])
                    got[key] = payload.get("digest")
                except (json.JSONDecodeError, KeyError, TypeError):
                    mismatch.append(f"{did}: 证据 raw_json 不可解析")
            for key, digest in expect.items():
                checked += 1
                if got.get(key) != digest:
                    mismatch.append(f"{did} {key}: 证据摘要 {str(got.get(key))[:12]} ≠ 复算 {digest[:12]}")
            if len(got) != len(expect):
                mismatch.append(f"{did}: 证据序列数 {len(got)} ≠ 记录折叠数 {len(expect)}")
    finally:
        con.close()
    return {"ok": not mismatch, "checked_series": checked, "mismatch": mismatch[:50]}
