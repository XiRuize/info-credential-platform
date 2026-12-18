# -*- coding: utf-8 -*-
"""原始落盘与规范化记录仓库，与数据扩展智能体 A 的落盘规范保持一致。

单个数据集目录::

    数据存储模块/raw/<dataset_id>/
        originals/            # 每次响应的原文（HTTP body / xlsx / json），文件名可追溯
        originals.sha256      # sha256sum 格式的原文清单（追加写，便于逐份复算）
        records.jsonl         # 规范化记录，一行一条；同一输入重跑逐字节相同
        _manifest.json        # 数据集体检表：来源、时间、行数、records 摘要、原文清单
        _source.md            # 人读的数据集说明（A 已提供的不覆盖）

幂等：``append()`` 以内容哈希为 record_id 去重，重复运行新增 0 行；
可追溯：``save_original()`` 同时写原文与 sha256，证据行可回放到具体文件。
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Iterator

from 数据分析模块.core.normalize import canonical_json, sha256_text

from .httpc import now_iso, sha256_bytes
from .spec import SourceSpec, dataset_dir


def iter_records(path: Path) -> Iterator[dict]:
    if not path.exists():
        return
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                continue


def record_key(rec: dict) -> str:
    """内容哈希即主键：同一记录重跑得到同一 key，不依赖上游是否给 ID。"""
    rid = rec.get("record_id")
    if isinstance(rid, str) and rid:
        return rid
    return "RK_" + sha256_text(canonical_json(rec))[:16]


def _business_json(rec: dict) -> str:
    """去掉抓取元信息后的业务内容：用于判断「这是不是同一条事实」。"""
    return canonical_json({k: v for k, v in rec.items() if k != "meta"})


@dataclass
class AppendResult:
    new: int = 0
    dup: int = 0
    rows: int = 0

    def as_dict(self) -> dict[str, int]:
        return {"new": self.new, "dup": self.dup, "rows": self.rows}


class DatasetStore:
    def __init__(self, dataset_id: str, root: Path | None = None):
        self.dataset_id = dataset_id
        self.dir = (root / dataset_id) if root else dataset_dir(dataset_id)
        self.originals = self.dir / "originals"
        self.records = self.dir / "records.jsonl"
        self.manifest_path = self.dir / "_manifest.json"
        self.source_md = self.dir / "_source.md"
        self._ids: set[str] | None = None
        self._rows: int | None = None
        self._index: dict[str, str] | None = None
        self._pending = 0

    # ------------------------------------------------------------ records
    def ensure(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        self.originals.mkdir(parents=True, exist_ok=True)

    def record_ids(self) -> set[str]:
        if self._ids is None:
            self._ids = {record_key(r) for r in iter_records(self.records)}
            self._rows = len(self._ids)
        return self._ids

    @property
    def rows(self) -> int:
        if self._rows is None:
            self.record_ids()
        return int(self._rows or 0)

    def append(self, records: Iterable[dict]) -> AppendResult:
        """追加未出现过的记录（按内容哈希去重），返回新增/重复/总行数。"""
        self.ensure()
        ids = self.record_ids()
        res = AppendResult()
        buf: list[str] = []
        for rec in records:
            key = record_key(rec)
            if key in ids:
                res.dup += 1
                continue
            ids.add(key)
            res.new += 1
            buf.append(canonical_json(rec))
        if buf:
            with self.records.open("a", encoding="utf-8", newline="\n") as f:
                for line in buf:
                    f.write(line + "\n")
            self._rows = (self._rows or 0) + len(buf)
        res.rows = self.rows
        return res

    def upsert(self, records: Iterable[dict], *, key_field: str) -> AppendResult:
        """按业务键（如 secucode）就地替换：业务字段未变则视为重复，不写新行。

        为什么不用内容哈希：F10 记录的 ``meta`` 每次抓取都会变（captured_at/sha256），
        用内容哈希会把「同一家公司同一份年报」重复写进 raw，污染行数与证据。
        业务字段（去掉 meta 后）相同即视为同一事实，保留首次抓取的 meta 以固定溯源。
        """
        self.ensure()
        existing: dict[str, dict] = {}
        order: list[str] = []
        for rec in iter_records(self.records):
            key = str(rec.get(key_field) or "")
            if not key:
                continue
            if key not in existing:
                order.append(key)
            existing[key] = rec
        res = AppendResult()
        for rec in records:
            key = str(rec.get(key_field) or "")
            if not key:
                continue
            old = existing.get(key)
            if old is None:
                existing[key] = rec
                order.append(key)
                res.new += 1
            elif _business_json(old) == _business_json(rec):
                res.dup += 1
            else:
                existing[key] = rec
                res.new += 1
        tmp = self.records.with_suffix(".jsonl.tmp")
        tmp.write_text("".join(canonical_json(existing[k]) + "\n" for k in order),
                       encoding="utf-8")
        tmp.replace(self.records)
        self._ids = {record_key(r) for r in existing.values()}
        self._rows = len(order)
        res.rows = self.rows
        return res

    def rewrite(self, records: Iterable[dict]) -> AppendResult:
        """整表重写（仅用于 adopt：从旧落盘一次性归并）。"""
        self.ensure()
        ids: set[str] = set()
        res = AppendResult()
        lines: list[str] = []
        for rec in records:
            key = record_key(rec)
            if key in ids:
                res.dup += 1
                continue
            ids.add(key)
            res.new += 1
            lines.append(canonical_json(rec))
        tmp = self.records.with_suffix(".jsonl.tmp")
        tmp.write_text("".join(line + "\n" for line in lines), encoding="utf-8")
        tmp.replace(self.records)
        self._ids = ids
        self._rows = len(ids)
        res.rows = self.rows
        return res

    # ------------------------------------------------------------ originals
    def _load_index(self) -> None:
        if self._index is not None:
            return
        idx: dict[str, str] = {}
        p = self.dir / "originals.sha256"
        if p.exists():
            for line in p.read_text(encoding="utf-8").splitlines():
                parts = line.split("  ", 1)
                if len(parts) == 2 and parts[1].strip():
                    idx[parts[1].strip()] = parts[0].strip()
        self._index = idx

    def flush_original_index(self) -> Path:
        """把 ``originals.sha256`` 整表重写为「按路径排序、路径唯一」的索引。

        旧实现是追加写：同一 URL 抓 N 次就有 N 行，长期下来索引膨胀且无法直接 diff。
        现在内存里维护 ``路径 → sha256``，落盘时排序去重，索引天然幂等。
        """
        self._load_index()
        assert self._index is not None
        lines = [f"{sha}  {rel}" for rel, sha in sorted(self._index.items())]
        path = self.dir / "originals.sha256"
        self.dir.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(line + "\n" for line in lines), encoding="utf-8")
        self._pending = 0
        return path

    def save_original(self, relpath: str, body: bytes) -> dict[str, Any]:
        self.ensure()
        rel = relpath.replace("\\", "/").lstrip("/")
        path = self.originals / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists() or path.read_bytes() != body:
            path.write_bytes(body)
        digest = sha256_bytes(body)
        self._load_index()
        assert self._index is not None
        self._index[f"originals/{rel}"] = digest
        self._pending += 1
        if self._pending >= 50:
            self.flush_original_index()
        return {"path": f"originals/{rel}", "bytes": len(body), "sha256": digest}

    def save_text(self, relpath: str, text: str) -> dict[str, Any]:
        """派生文本（PDF 抽取结果）落 ``texts/``，不进 originals 索引（原文另有哈希）。"""
        self.ensure()
        rel = relpath.replace("\\", "/").lstrip("/")
        path = self.dir / "texts" / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return {"path": f"texts/{rel}", "chars": len(text), "sha256": sha256_text(text)}

    # ------------------------------------------------------------ manifest
    def records_sha256(self) -> str:
        if not self.records.exists():
            return ""
        return sha256_bytes(self.records.read_bytes())

    def write_manifest(self, spec: SourceSpec, **extra: Any) -> dict[str, Any]:
        self.ensure()
        originals = sorted(p for p in self.originals.rglob("*") if p.is_file())
        texts = sorted(p for p in (self.dir / "texts").rglob("*") if p.is_file()) if (self.dir / "texts").exists() else []
        self.flush_original_index()
        manifest = {
            "dataset_id": self.dataset_id,
            "name": spec.name,
            "source_id": spec.source_id,
            "publisher": spec.publisher,
            "kind": spec.kind,
            "source_url": spec.endpoint,
            "integration_mode": spec.integration_mode,
            "confidence": spec.confidence,
            "captured_by": "agent:collect-engineering",
            "retrieved_at": now_iso(),
            "rows": self.rows,
            "records_sha256": self.records_sha256(),
            "originals": {"count": len(originals), "dir": "originals/",
                          "index": "originals.sha256", "index_rows": len(self._index or {})},
            "texts": {"count": len(texts), "dir": "texts/"},
            "notes": spec.notes,
        }
        manifest.update({k: v for k, v in extra.items() if v is not None})
        self.manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=1),
                                      encoding="utf-8")
        return manifest

    def ensure_source_md(self, spec: SourceSpec) -> Path:
        """人读说明：已存在（例如 A 交付的）不覆盖。"""
        if self.source_md.exists():
            return self.source_md
        self.ensure()
        self.source_md.write_text(
            f"""# {self.dataset_id} · {spec.name}

| 项 | 内容 |
|---|---|
| dataset_id | `{self.dataset_id}` |
| source_id | `{spec.source_id}` |
| 发布方 | {spec.publisher} |
| 主入口 | {spec.endpoint} |
| 信源分级 | {spec.grade} |
| 集成方式 | {spec.integration_mode} |
| 增量键 | `{spec.incremental_key}` |
| 频率 | {spec.freq} |
| 置信度 | {spec.confidence} |

## 落盘

- `originals/`：原文逐份落盘，逐份 SHA-256 记入 `originals.sha256`（sha256sum 格式）；
- `records.jsonl`：规范化记录，一行一条，内容哈希去重；
- `_manifest.json`：行数、records 摘要、原文份数。

## 备注

{spec.notes or '—'}

> 采集纪律：只访问公开页面/接口，单源低频、失败退避，不绕过验证码与风控。
""",
            encoding="utf-8")
        return self.source_md