#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gulf-sourcing-agent 外部仓库探查、追踪与可复用资产同步。

用法:
    python scripts/gulf_sourcing_sync.py                 # 探查 + 同步可复用数据/参考代码 + 写报告
    python scripts/gulf_sourcing_sync.py --no-sync       # 只探查与 diff，不改动 数据存储模块/raw
    python scripts/gulf_sourcing_sync.py --json          # 额外输出机器可读摘要

追踪状态落在 数据获取模块/external_sync/gulf_sourcing_agent/state.json；
每次同步的摘要追加到同目录 history.jsonl；人读报告写到 数据获取模块/文档/外部借鉴/。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_EXTERNAL = Path(
    os.getenv(
        "GULF_SOURCING_DIR",
        r"C:\Users\生升\Documents\deepseek-harness\default-workspace\gulf-sourcing-agent",
    )
)
SYNC_DIR = ROOT / "数据获取模块" / "external_sync" / "gulf_sourcing_agent"
RAW = ROOT / "数据存储模块" / "raw"
REPORT_MD = ROOT / "数据获取模块" / "文档" / "外部借鉴" / "gulf-sourcing-agent-同步报告.md"
CST = timezone(timedelta(hours=8))

EXCLUDE_DIRS = {".git", "__pycache__", ".pytest_cache", ".venv", "venv", "node_modules", "tmp"}
EXCLUDE_PREFIXES = ("tests/_tmp/", "tests/tmp", "data/tmp/")

# 可复用表的白名单：只导出这些表到 raw/<dataset_id>/records.jsonl，随后由 v4 build 入库。
SQLITE_EXPORTS: dict[str, dict] = {
    "ds_un_sanctions": {
        "table": "sanctions_name",
        "source_url": "https://scsanctions.un.org/resources/xml/en/consolidated.xml",
        "csv_note": "UN 安理会综合制裁名单（对外公开 XML，外部仓适配器解析后入 sanctions_name）",
    },
    "ds_un_comtrade_sa": {
        "table": "trade_flow",
        "source_url": "https://comtradeapi.un.org/public/v1/preview/C/A/HS",
        "csv_note": "UN Comtrade 沙特进口（HS 8504/8544/8536，2020-2024）",
    },
    "ds_gulf_tender_estimate": {
        "table": "tender_estimate",
        "source_url": "",
        "csv_note": "中东招标台账·估算表（内部 dataroom，来源 xlsx 见各行 source_file）",
    },
    "ds_gulf_estimate_anchor": {
        "table": "estimate_anchor",
        "source_url": "",
        "csv_note": "中东招标台账·估算基准与锚点（内部 dataroom）",
    },
    "ds_gulf_sovereign_channel": {
        "table": "sovereign_channel",
        "source_url": "",
        "csv_note": "中东主权基金采购通道（内部 dataroom）",
    },
    "ds_gulf_source_portal": {
        "table": "source_portal",
        "source_url": "",
        "csv_note": "中东招标信源门户台账（内部 dataroom）",
    },
}

# 需要保留上游原文快照的代码/规则文件（用于 diff 与后续人工适配复核）
CODE_REFS = [
    "pipeline/tender/deadline.py",
    "pipeline/resolve/entities.py",
    "pipeline/verify/sanctions.py",
    "data/sources/un_sanctions/adapter.py",
    "data/sources/comtrade/adapter.py",
    "data/sources/comtrade/fetch_trade.py",
    "data/schema/008_sanctions.sqlite.sql",
    "data/schema/009_trade_flow.sqlite.sql",
    "rules/sources/registry.json",
]


def now_iso() -> str:
    return datetime.now(CST).replace(microsecond=0).isoformat()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def write_json(path: Path, obj) -> None:
    atomic_write(path, (json.dumps(obj, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))


def git_info(src: Path) -> dict:
    def run(*args: str) -> str:
        try:
            return subprocess.check_output(["git", "-C", str(src), *args], text=True, encoding="utf-8", errors="replace").strip()
        except Exception:
            return ""

    return {
        "head": run("rev-parse", "HEAD"),
        "last_commit": run("log", "-1", "--format=%ad %h %s", "--date=format:%Y-%m-%d %H:%M"),
        "branch": run("rev-parse", "--abbrev-ref", "HEAD"),
        "dirty": bool(run("status", "--porcelain")),
    }


def skip_file(rel: str) -> bool:
    if rel.endswith(".pyc") or "__pycache__/" in rel:
        return True
    if any(rel.startswith(p) for p in EXCLUDE_PREFIXES):
        return True
    return False


def snapshot_tree(src: Path) -> dict:
    files: dict[str, dict] = {}
    total = 0
    for p in sorted(src.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(src).as_posix()
        parts = set(rel.split("/")[:-1])
        if parts & EXCLUDE_DIRS and not rel.startswith(("data/sources", "tests/fixtures")):
            continue
        if skip_file(rel):
            continue
        try:
            st = p.stat()
            files[rel] = {
                "size": st.st_size,
                "mtime": datetime.fromtimestamp(st.st_mtime, CST).replace(microsecond=0).isoformat(),
                "sha256": sha256_file(p),
            }
            total += st.st_size
        except OSError:
            continue
    db_path = src / "data" / "gulf_sourcing.sqlite3"
    db_meta = None
    if db_path.exists():
        db_meta = {
            "path": "data/gulf_sourcing.sqlite3",
            "size": db_path.stat().st_size,
            "sha256": sha256_file(db_path),
            "mtime": datetime.fromtimestamp(db_path.stat().st_mtime, CST).replace(microsecond=0).isoformat(),
        }
    return {
        "generated_at": now_iso(),
        "source_root": str(src),
        "git": git_info(src),
        "stats": {"files": len(files), "bytes": total},
        "sqlite": db_meta,
        "files": files,
    }


def diff_snapshots(old: dict | None, new: dict) -> dict:
    old_files = (old or {}).get("files", {})
    new_files = new.get("files", {})
    added = sorted(set(new_files) - set(old_files))
    removed = sorted(set(old_files) - set(new_files))
    modified = sorted(
        k for k in (set(old_files) & set(new_files)) if old_files[k].get("sha256") != new_files[k].get("sha256")
    )
    old_db = (old or {}).get("sqlite") or {}
    new_db = new.get("sqlite") or {}
    db_changed = bool(new_db) and old_db.get("sha256") != new_db.get("sha256")
    return {"added": added, "modified": modified, "removed": removed, "sqlite_changed": db_changed}


def relevant_changes(diff: dict) -> list[str]:
    prefixes = (
        "data/dataroom/",
        "data/sources/",
        "data/schema/",
        "data/gulf_sourcing.sqlite3",
        "pipeline/",
        "rules/sources/",
        "README.md",
    )
    out = []
    for cat in ("added", "modified", "removed"):
        for rel in diff[cat]:
            if rel.startswith(prefixes):
                out.append(f"{cat}: {rel}")
    if diff.get("sqlite_changed"):
        out.append("modified: data/gulf_sourcing.sqlite3")
    return out


def copy_dataroom(src: Path) -> dict:
    sdir = src / "data" / "dataroom"
    out_dir = RAW / "ds_gulf_dataroom"
    if not sdir.exists():
        return {"status": "missing"}
    out_dir.mkdir(parents=True, exist_ok=True)
    files = {}
    for p in sorted(sdir.iterdir()):
        if not p.is_file() or p.suffix.lower() not in (".csv", ".json"):
            continue
        dst = out_dir / p.name
        shutil.copy2(p, dst)
        files[p.name] = {"bytes": dst.stat().st_size, "sha256": sha256_file(dst)}
    meta = {
        "dataset_id": "ds_gulf_dataroom",
        "source_root": str(src),
        "source_dir": "data/dataroom",
        "copied_at": now_iso(),
        "note": "外部仓已由三份本地 xlsx 归一化的 dataroom CSV；联系人数据仅本地 raw 存档，不入 git。",
        "files": files,
    }
    write_json(out_dir / "_provenance.json", meta)
    return {"path": str(out_dir.relative_to(ROOT)), "files": len(files)}


def copy_comtrade_originals(src: Path) -> None:
    sdir = src / "data" / "sources" / "comtrade"
    if not sdir.exists():
        return
    out_dir = RAW / "ds_un_comtrade_sa" / "originals"
    out_dir.mkdir(parents=True, exist_ok=True)
    for p in sorted(sdir.glob("*.csv")):
        shutil.copy2(p, out_dir / p.name)


def export_sqlite_tables(src: Path, external_sha: str) -> dict:
    db_path = src / "data" / "gulf_sourcing.sqlite3"
    if not db_path.exists():
        return {"status": "missing"}
    uri = "file:///" + db_path.resolve().as_posix().lstrip("/") + "?mode=ro"
    con = sqlite3.connect(uri, uri=True)
    con.row_factory = sqlite3.Row
    out: dict[str, dict] = {}
    try:
        for dataset_id, spec in SQLITE_EXPORTS.items():
            table = spec["table"]
            exists = con.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
            ).fetchone()
            if not exists:
                out[dataset_id] = {"rows": 0, "status": "missing_table"}
                continue
            cols = [r[1] for r in con.execute(f'PRAGMA table_info("{table}")')]
            rows = con.execute(f'SELECT * FROM "{table}" ORDER BY rowid').fetchall()
            lines = []
            for row in rows:
                obj = {c: row[c] for c in cols}
                lines.append(json.dumps(obj, ensure_ascii=False))
            payload = ("\n".join(lines) + ("\n" if lines else "")).encode("utf-8")
            out_dir = RAW / dataset_id
            out_dir.mkdir(parents=True, exist_ok=True)
            rec_path = out_dir / "records.jsonl"
            atomic_write(rec_path, payload)
            meta = {
                "dataset_id": dataset_id,
                "source_table": table,
                "source_db": f"data/gulf_sourcing.sqlite3",
                "source_db_sha256": external_sha,
                "source_url": spec["source_url"],
                "note": spec["csv_note"],
                "exported_at": now_iso(),
                "rows": len(rows),
                "bytes": len(payload),
                "sha256": sha256_text("\n".join(lines) + ("\n" if lines else "")),
                "columns": cols,
            }
            write_json(out_dir / "_manifest.json", meta)
            out[dataset_id] = {"rows": len(rows), "sha256": meta["sha256"], "path": f"数据存储模块/raw/{dataset_id}/records.jsonl"}
    finally:
        con.close()
    copy_comtrade_originals(src)
    return out


def copy_code_refs(src: Path) -> dict:
    out = {}
    ref_root = SYNC_DIR / "code_ref"
    for rel in CODE_REFS:
        p = src / rel
        if not p.exists():
            out[rel] = "missing"
            continue
        dst = ref_root / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, dst)
        out[rel] = sha256_file(dst)
    # 合规源注册表另存一份，供后续合并登记时对照
    reg = src / "rules" / "sources" / "registry.json"
    if reg.exists():
        write_json(SYNC_DIR / "reference" / "gulf_sources_registry.json", json.loads(reg.read_text(encoding="utf-8")))
    return out


def write_report(src: Path, snap: dict, diff: dict, sync_info: dict | None, previous_commit: str = "") -> None:
    lines = [
        "# gulf-sourcing-agent 同步探查报告",
        "",
        f"- 探查时间：{snap['generated_at']}",
        f"- 外部仓库：`{snap['source_root']}`",
        f"- Git：`{snap['git'].get('head','')[:10]}` {snap['git'].get('last_commit','')}（工作区{'有' if snap['git'].get('dirty') else '无'}未提交改动）",
        f"- 文件追踪：{snap['stats']['files']} 个文件 / {snap['stats']['bytes']/1024/1024:.1f} MB；SQLite：{(snap.get('sqlite') or {}).get('size',0)/1024/1024:.1f} MB",
        "",
        "## 本次变化",
        "",
    ]
    if not previous_commit and not (diff["added"] or diff["modified"] or diff["removed"]):
        lines.append("- 首次建立基线，无历史 diff。")
    else:
        lines.append(f"- 新增 {len(diff['added'])} / 修改 {len(diff['modified'])} / 删除 {len(diff['removed'])}；外部 SQLite {'有变化' if diff['sqlite_changed'] else '无变化'}")
        rel = relevant_changes(diff)
        if rel:
            lines.append("- 与花旗杯相关的变更（前 40 条）：")
            for item in rel[:40]:
                lines.append(f"  - {item}")
            if len(rel) > 40:
                lines.append(f"  - ……其余 {len(rel)-40} 条见 state/历史记录")
        else:
            lines.append("- 暂无与花旗杯复用面相关的新变更。")
    lines += ["", "## 已同步落盘（自动，可重复执行）", ""]
    if sync_info:
        lines += ["| 落盘位置 | 内容 | 行数/文件 |", "|---|---|---|"]
        d = sync_info.get("dataroom") or {}
        if d.get("path"):
            lines.append(f"| `{d['path']}` | 中东 dataroom CSV（tender_notice/company_email/chamber_email 等） | {d.get('files',0)} 个文件 |")
        for ds, info in (sync_info.get("tables") or {}).items():
            if isinstance(info, dict) and "rows" in info:
                lines.append(f"| `数据存储模块/raw/{ds}/records.jsonl` | {SQLITE_EXPORTS[ds]['csv_note']} | {info.get('rows')} 行 |")
        ref_root = SYNC_DIR.relative_to(ROOT).as_posix()
        lines.append(f"| `{ref_root}/code_ref/` | 上游可复用代码/规则原文快照（供 diff 与人工复核） | {len([k for k,v in (sync_info.get('code_refs') or {}).items() if v != 'missing'])} 个文件 |")
        lines += [
            "",
            "## 接入约定",
            "",
            "- 数据表由 `数据存储模块/warehouse/build.py::load_gulf_reuse()` 读 `数据存储模块/raw/<dataset>/records.jsonl` 写入 `07_market` 并生成 06 证据行；`ds_un_sanctions` / `ds_un_comtrade_sa` / `ds_gulf_tender_estimate` / `ds_gulf_estimate_anchor` / `ds_gulf_sovereign_channel` / `ds_gulf_source_portal` 已登记。",
            "- `ds_gulf_dataroom`（含 tender_notice 24k+ 与联系人 CSV）仅本地 raw 存档：tender_notice 与既有 `sovereign_tenders` 大面积重合，待做差集后再决定是否增量并入 `04_signal.tender`。",
            "- 上游 `pipeline/` 代码改动只进入 `code_ref/` 并在本报告标出，不自动覆盖已适配的 `数据获取模块/reuse/gulf_sourcing/`；需运行相关单测后再人工采用。",
            "- 联系方式 CSV 只落 `数据存储模块/raw/`（已被 .gitignore 忽略），不入 git、不转售。",
        ]
    else:
        lines.append("- 本次为 `--no-sync` 探查，未写 raw 数据。")
    lines += [
        "",
        "## 下一步",
        "",
        "- 若 `data/dataroom/tender_notice.csv` 或外部 `gulf_sourcing.sqlite3` 出现新行，复查 `ds_gulf_tender_delta` 差集与新增数据源。",
        "- 若 `pipeline/` 匹配/制裁/到期模块有更新，复核 `数据获取模块/reuse/gulf_sourcing/` 并补测试。",
        "",
    ]
    REPORT_MD.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(REPORT_MD, "\n".join(lines).encode("utf-8"))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="探查并同步 gulf-sourcing-agent 的可复用资产")
    ap.add_argument("--external", type=Path, default=DEFAULT_EXTERNAL, help="gulf-sourcing-agent 仓库路径")
    ap.add_argument("--no-sync", action="store_true", help="只探查与 diff，不写 raw")
    ap.add_argument("--json", action="store_true", help="额外输出机器可读摘要")
    args = ap.parse_args(argv)

    src: Path = args.external
    if not src.exists():
        print(f"外部仓库不存在: {src}", file=sys.stderr)
        return 1

    SYNC_DIR.mkdir(parents=True, exist_ok=True)
    state_path = SYNC_DIR / "state.json"
    old = None
    if state_path.exists():
        try:
            old = json.loads(state_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            old = None

    snap = snapshot_tree(src)
    diff = diff_snapshots(old, snap)
    sync_info = None
    if not args.no_sync:
        sync_info = {
            "dataroom": copy_dataroom(src),
            "tables": export_sqlite_tables(src, (snap.get("sqlite") or {}).get("sha256", "")),
            "code_refs": copy_code_refs(src),
        }
        state_to_save = dict(snap)
        state_to_save["last_sync"] = {"at": now_iso(), "tables": {k: (v.get("rows") if isinstance(v, dict) else None) for k, v in sync_info["tables"].items()}}
        write_json(state_path, state_to_save)
        prev_commit = ((old or {}).get("git") or {}).get("head", "")
        write_report(src, snap, diff, sync_info, prev_commit)
        summary = {
            "time": snap["generated_at"],
            "external": str(src),
            "git_head": snap["git"].get("head", ""),
            "commit": snap["git"].get("last_commit", ""),
            "dirty": snap["git"].get("dirty", False),
            "files": snap["stats"]["files"],
            "diff": {k: len(v) if isinstance(v, list) else v for k, v in diff.items()},
            "tables": {k: (v.get("rows") if isinstance(v, dict) else None) for k, v in sync_info["tables"].items()},
            "report": str(REPORT_MD.relative_to(ROOT)),
        }
        with (SYNC_DIR / "history.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(summary, ensure_ascii=False) + "\n")
    else:
        prev_commit = ((old or {}).get("git") or {}).get("head", "")
        summary = {
            "time": snap["generated_at"],
            "external": str(src),
            "git_head": snap["git"].get("head", ""),
            "commit": snap["git"].get("last_commit", ""),
            "dirty": snap["git"].get("dirty", False),
            "files": snap["stats"]["files"],
            "diff": {k: len(v) if isinstance(v, list) else v for k, v in diff.items()},
        }
        write_report(src, snap, diff, None, prev_commit)

    print(json.dumps(summary, ensure_ascii=False, indent=1))
    if args.json:
        print(json.dumps({"snapshot_stats": snap["stats"], "diff": {k: (len(v) if isinstance(v, list) else v) for k, v in diff.items()}}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())