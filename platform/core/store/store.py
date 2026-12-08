"""C4 SQLite 实现 —— 语义参考实现（Postgres 落地后接口不变）。"""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from core.chain import ChainEntry, HashChain, verify_with_anchor
from core.normalize import jcs

_SCHEMA = """
CREATE TABLE IF NOT EXISTS blobs (
    content_hash TEXT PRIMARY KEY,          -- 裸 hex（blob:sha256:<hex> 的 <hex>）
    data         BLOB NOT NULL,
    size         INTEGER NOT NULL,
    created_at   TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS objects (
    obj_id     TEXT NOT NULL,
    version    INTEGER NOT NULL,
    type       TEXT NOT NULL,
    koujing    TEXT,
    confidence TEXT NOT NULL CHECK (confidence IN ('high','medium','low')),
    obj_hash   TEXT NOT NULL,               -- 覆盖 type+koujing+confidence+payload（不含 id/版本）
    payload    TEXT NOT NULL,               -- JCS 规范化 JSON
    created_at TEXT NOT NULL,
    PRIMARY KEY (obj_id, version)
);
CREATE TABLE IF NOT EXISTS chain_entries (
    seq          INTEGER PRIMARY KEY,
    prev_hash    TEXT NOT NULL,
    payload_hash TEXT NOT NULL,
    entry_hash   TEXT NOT NULL UNIQUE,
    created_at   TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS decisions (
    decision_id TEXT PRIMARY KEY,           -- ULID
    payload_hash TEXT NOT NULL,             -- 决策内容哈希（JCS 后）
    blob_ref    TEXT NOT NULL,              -- 证据 Blob 引用
    created_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS anchors (
    date      TEXT PRIMARY KEY,
    tree_size INTEGER NOT NULL,
    root      TEXT NOT NULL,
    alg       TEXT NOT NULL,
    mac       TEXT NOT NULL,
    sealed_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    action     TEXT NOT NULL,
    detail     TEXT NOT NULL,               -- JSON
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS object_provenance (
    obj_id        TEXT NOT NULL,
    version       INTEGER NOT NULL,
    raw_id        TEXT NOT NULL,
    source_id     TEXT NOT NULL,
    snapshot_hash TEXT NOT NULL,            -- raw content_hash（接入层原始字节哈希）
    created_at    TEXT NOT NULL,
    PRIMARY KEY (obj_id, version, snapshot_hash)
);
CREATE TABLE IF NOT EXISTS object_links (
    src_obj_id  TEXT NOT NULL,              -- 提及方（如 tender）
    src_version INTEGER NOT NULL,
    role        TEXT NOT NULL,              -- 提及角色：buyer/winner/supplier/contractor
    dst_obj_id  TEXT NOT NULL,              -- 被提及实体（type=entity）
    dst_version INTEGER NOT NULL,
    alias_used  TEXT NOT NULL,              -- 原文里的名字形态（未规范化）
    match_kind  TEXT NOT NULL CHECK (match_kind IN ('exact','review','group')),
    created_at  TEXT NOT NULL,
    PRIMARY KEY (src_obj_id, src_version, role, alias_used, dst_obj_id)
);
"""


def _utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Store:
    """三区存储，唯一写入口。单连接 + 线程锁（演示环境够用）。"""

    def __init__(self, path: str | Path = ":memory:", audit_sink: Callable[[dict], None] | None = None) -> None:
        self._conn = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._conn.executescript(_SCHEMA)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._lock = threading.Lock()
        self._audit_sink = audit_sink

    def close(self) -> None:
        self._conn.close()

    # ------------------------------------------------------------------
    # 事务原语
    # ------------------------------------------------------------------

    @contextmanager
    def _tx(self):
        """显式事务：BEGIN IMMEDIATE → COMMIT / ROLLBACK。"""
        self._conn.execute("BEGIN IMMEDIATE")
        try:
            yield
            self._conn.execute("COMMIT")
        except BaseException:
            self._conn.execute("ROLLBACK")
            raise

    def _audit(self, action: str, detail: dict[str, Any]) -> None:
        """审计日志必须在调用方的事务内写（保证与业务记录同生共死）。"""
        self._conn.execute(
            "INSERT INTO audit_log (action, detail, created_at) VALUES (?, ?, ?)",
            (action, json.dumps(detail, ensure_ascii=False), _utc()),
        )
        if self._audit_sink:
            self._audit_sink({"action": action, **detail})

    # ------------------------------------------------------------------
    # Blob 区（只增不改，内容寻址）
    # ------------------------------------------------------------------

    def put_blob(self, data: bytes) -> str:
        """写入原始载体，返回 blob:sha256:<hex> 引用。同哈希重写必须同内容。"""
        digest = hashlib_sha256(data)
        ref = f"blob:sha256:{digest}"
        with self._lock, self._tx():
            row = self._conn.execute(
                "SELECT data FROM blobs WHERE content_hash = ?", (digest,)
            ).fetchone()
            if row is None:
                self._conn.execute(
                    "INSERT INTO blobs (content_hash, data, size, created_at) VALUES (?, ?, ?, ?)",
                    (digest, data, len(data), _utc()),
                )
                self._audit("blob.put", {"ref": ref, "size": len(data)})
            elif row[0] != data:
                raise ValueError("哈希碰撞或写坏：同 content_hash 但内容不同，拒绝覆盖")
        return ref

    def get_blob(self, ref: str) -> bytes:
        if not ref.startswith("blob:sha256:"):
            raise ValueError(f"非法 blob 引用: {ref}")
        digest = ref.removeprefix("blob:sha256:")
        row = self._conn.execute("SELECT data FROM blobs WHERE content_hash = ?", (digest,)).fetchone()
        if row is None:
            raise KeyError(f"blob 不存在: {ref}")
        return row[0]

    # ------------------------------------------------------------------
    # 对象区（版本化，可重建）
    # ------------------------------------------------------------------

    def put_object(
        self,
        *,
        obj_id: str,
        obj_type: str,
        payload: dict[str, Any],
        confidence: str,
        koujing: dict[str, Any] | None = None,
        version: int | None = None,
    ) -> dict[str, Any]:
        """写入归一对象。obj_hash 覆盖业务内容（不含 obj_id/版本——那是地址不是内容）。"""
        content_hash = jcs.sha256_of_canonical(
            {"type": obj_type, "koujing": koujing, "confidence": confidence, "payload": payload}
        )
        if version is None:
            row = self._conn.execute(
                "SELECT MAX(version) FROM objects WHERE obj_id = ?", (obj_id,)
            ).fetchone()
            version = (row[0] or 0) + 1
        canonical_payload = jcs.canonicalize(payload)
        with self._lock, self._tx():
            self._conn.execute(
                "INSERT INTO objects (obj_id, version, type, koujing, confidence, obj_hash, payload, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    obj_id,
                    version,
                    obj_type,
                    jcs.canonicalize(koujing) if koujing else None,
                    confidence,
                    content_hash,
                    canonical_payload,
                    _utc(),
                ),
            )
            self._audit("object.put", {"obj_id": obj_id, "version": version, "obj_hash": content_hash})
        return {"obj_id": obj_id, "version": version, "obj_hash": content_hash}

    def add_provenance(self, obj_id: str, version: int, raw_id: str, source_id: str, snapshot_hash: str) -> None:
        """登记对象出处（L2 归一层调用；与对象写入同事务由调用方保证）。"""
        with self._lock, self._tx():
            self._conn.execute(
                "INSERT OR IGNORE INTO object_provenance (obj_id, version, raw_id, source_id, snapshot_hash, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (obj_id, version, raw_id, source_id, snapshot_hash, _utc()),
            )
            self._audit("provenance.add", {"obj_id": obj_id, "version": version, "raw_id": raw_id})

    def get_provenance(self, obj_id: str, version: int | None = None) -> list[dict[str, Any]]:
        """取对象出处。version=None 时合并全部版本（按 snapshot_hash 去重）。"""
        if version is None:
            rows = self._conn.execute(
                "SELECT raw_id, source_id, snapshot_hash, MAX(created_at) FROM object_provenance"
                " WHERE obj_id = ? GROUP BY snapshot_hash ORDER BY created_at",
                (obj_id,),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT raw_id, source_id, snapshot_hash FROM object_provenance"
                " WHERE obj_id = ? AND version = ?",
                (obj_id, version),
            ).fetchall()
        return [{"raw_id": r[0], "source_id": r[1], "snapshot_hash": r[2]} for r in rows]

    def get_object(self, obj_id: str, version: int | None = None) -> dict[str, Any]:
        if version is None:
            row = self._conn.execute(
                "SELECT obj_id, version, type, koujing, confidence, obj_hash, payload, created_at"
                " FROM objects WHERE obj_id = ? ORDER BY version DESC LIMIT 1",
                (obj_id,),
            ).fetchone()
        else:
            row = self._conn.execute(
                "SELECT obj_id, version, type, koujing, confidence, obj_hash, payload, created_at"
                " FROM objects WHERE obj_id = ? AND version = ?",
                (obj_id, version),
            ).fetchone()
        if row is None:
            raise KeyError(f"对象不存在: {obj_id} v{version}")
        keys = ["obj_id", "version", "type", "koujing", "confidence", "obj_hash", "payload", "created_at"]
        out = dict(zip(keys, row))
        out["payload"] = json.loads(out["payload"])
        out["koujing"] = json.loads(out["koujing"]) if out["koujing"] else None
        return out

    def add_link(self, src_obj_id: str, src_version: int, role: str,
                 dst_obj_id: str, dst_version: int, alias_used: str, match_kind: str) -> None:
        """登记对象间提及关系（B3 实体解析层调用）。同键重复幂等。"""
        with self._lock, self._tx():
            self._conn.execute(
                "INSERT OR IGNORE INTO object_links"
                " (src_obj_id, src_version, role, dst_obj_id, dst_version, alias_used, match_kind, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (src_obj_id, src_version, role, dst_obj_id, dst_version, alias_used, match_kind, _utc()),
            )
            self._audit("link.add", {"src": src_obj_id, "role": role, "dst": dst_obj_id,
                                     "match": match_kind})

    def get_links(self, *, src_obj_id: str | None = None,
                  dst_obj_id: str | None = None) -> list[dict[str, Any]]:
        """按提及方或被提及方查链接（至少给一个方向）。"""
        if src_obj_id is None and dst_obj_id is None:
            raise ValueError("src_obj_id / dst_obj_id 至少指定一个")
        keys = ["src_obj_id", "src_version", "role", "dst_obj_id", "dst_version",
                "alias_used", "match_kind", "created_at"]
        if src_obj_id is not None:
            rows = self._conn.execute(
                "SELECT src_obj_id, src_version, role, dst_obj_id, dst_version, alias_used,"
                " match_kind, created_at FROM object_links WHERE src_obj_id = ?", (src_obj_id,)
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT src_obj_id, src_version, role, dst_obj_id, dst_version, alias_used,"
                " match_kind, created_at FROM object_links WHERE dst_obj_id = ?", (dst_obj_id,)
            ).fetchall()
        return [dict(zip(keys, r)) for r in rows]

    # ------------------------------------------------------------------
    # 链区（只追加）
    # ------------------------------------------------------------------

    def append_chain(self, payload_hash: str) -> ChainEntry:
        """追加凭证条目。seq/prev_hash 由存储层管理，调用方不可指定。"""
        with self._lock, self._tx():
            row = self._conn.execute(
                "SELECT seq, entry_hash FROM chain_entries ORDER BY seq DESC LIMIT 1"
            ).fetchone()
            seq = (row[0] + 1) if row else 0
            prev = row[1] if row else "genesis"
            entry = ChainEntry(seq=seq, prev_hash=prev, payload_hash=payload_hash)
            self._conn.execute(
                "INSERT INTO chain_entries (seq, prev_hash, payload_hash, entry_hash, created_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (entry.seq, entry.prev_hash, entry.payload_hash, entry.entry_hash, _utc()),
            )
            self._audit("chain.append", {"seq": entry.seq, "entry_hash": entry.entry_hash})
        return entry

    def chain_entries(self) -> list[ChainEntry]:
        rows = self._conn.execute(
            "SELECT seq, prev_hash, payload_hash, entry_hash FROM chain_entries ORDER BY seq"
        ).fetchall()
        return [ChainEntry(seq=r[0], prev_hash=r[1], payload_hash=r[2], entry_hash=r[3]) for r in rows]

    # ------------------------------------------------------------------
    # 决策与证据同事务（DoD：故障注入后不出现"有日志无记录"）
    # ------------------------------------------------------------------

    def commit_decision(self, decision: dict[str, Any], evidence: bytes, *, _fault_hook: Callable[[], None] | None = None) -> dict[str, Any]:
        """决策记录 + 证据 Blob + 审计日志，一个事务。

        _fault_hook 仅用于故障注入测试：在证据落库后、决策记录写入前调用。
        """
        blob_ref = None  # 在事务内写入，保证原子
        from core.normalize import ulid as _ulid

        decision_id = _ulid.new_id()
        decision_hash = jcs.sha256_of_canonical(decision)
        with self._lock, self._tx():
            digest = hashlib_sha256(evidence)
            exists = self._conn.execute(
                "SELECT 1 FROM blobs WHERE content_hash = ?", (digest,)
            ).fetchone()
            if not exists:
                self._conn.execute(
                    "INSERT INTO blobs (content_hash, data, size, created_at) VALUES (?, ?, ?, ?)",
                    (digest, evidence, len(evidence), _utc()),
                )
            blob_ref = f"blob:sha256:{digest}"
            if _fault_hook is not None:
                _fault_hook()  # 这里抛出 → 整个事务回滚（blob、决策、审计一起消失）
            self._conn.execute(
                "INSERT INTO decisions (decision_id, payload_hash, blob_ref, created_at) VALUES (?, ?, ?, ?)",
                (decision_id, decision_hash, blob_ref, _utc()),
            )
            self._audit(
                "decision.commit",
                {"decision_id": decision_id, "payload_hash": decision_hash, "blob_ref": blob_ref},
            )
        return {"decision_id": decision_id, "payload_hash": decision_hash, "blob_ref": blob_ref}

    def get_decision(self, decision_id: str) -> dict[str, Any]:
        row = self._conn.execute(
            "SELECT decision_id, payload_hash, blob_ref, created_at FROM decisions WHERE decision_id = ?",
            (decision_id,),
        ).fetchone()
        if row is None:
            raise KeyError(f"决策不存在: {decision_id}")
        return dict(zip(["decision_id", "payload_hash", "blob_ref", "created_at"], row))

    # ------------------------------------------------------------------
    # 每日锚点（防截断）
    # ------------------------------------------------------------------

    def seal_day(self, anchor_backend, date: str | None = None) -> dict[str, Any]:
        """对当日链全量求 Merkle 根并锚定。anchor_backend 需提供 .seal(root, tree_size, date)。"""
        from core.chain.merkle import mth

        entries = self.chain_entries()
        if not entries:
            raise ValueError("链为空，无可锚定内容")
        root = "sha256:" + mth(HashChain.leaf_hashes(entries)).hex()
        record = anchor_backend.seal(root=root, tree_size=len(entries), date=date)
        with self._lock, self._tx():
            self._conn.execute(
                "INSERT OR REPLACE INTO anchors (date, tree_size, root, alg, mac, sealed_at) VALUES (?, ?, ?, ?, ?, ?)",
                (record["date"], record["tree_size"], record["root"], record.get("alg", "hmac-sha256"), record["mac"], _utc()),
            )
            self._audit("anchor.seal", {"date": record["date"], "tree_size": record["tree_size"]})
        return record

    def verify_integrity(self, anchor_key: bytes) -> dict[str, Any]:
        """L5 只读完整性审计：Blob 重哈希 + 链验证 + 锚点比对。"""
        report: dict[str, Any] = {"blobs_ok": True, "chain_ok": True, "anchor_ok": True, "problems": []}

        for digest, data in self._conn.execute("SELECT content_hash, data FROM blobs"):
            if hashlib_sha256(data) != digest:
                report["blobs_ok"] = False
                report["problems"].append(f"blob 内容与哈希不符: {digest[:16]}…")

        entries = self.chain_entries()
        ok, break_at = HashChain.verify(entries)
        if not ok:
            report["chain_ok"] = False
            report["problems"].append(f"链断裂于 seq={break_at}")

        row = self._conn.execute(
            "SELECT date, tree_size, root, alg, mac FROM anchors ORDER BY date DESC LIMIT 1"
        ).fetchone()
        if row is not None:
            from core.chain import verify_anchor_record
            from core.chain.merkle import mth

            record = {"date": row[0], "tree_size": row[1], "root": row[2], "alg": row[3], "mac": row[4]}
            if not verify_anchor_record(record, anchor_key):
                report["anchor_ok"] = False
                report["problems"].append("锚点 MAC 校验失败（记录被改写）")
            else:
                ok, reason = verify_with_anchor(entries, record)
                if not ok:
                    report["anchor_ok"] = False
                    report["problems"].append(f"链与锚点不符: {reason}")
        else:
            report["problems"].append("尚无锚点记录（链无外部承诺）")
        return report

    # ------------------------------------------------------------------
    # L5 只读统计
    # ------------------------------------------------------------------

    def stats(self) -> dict[str, int]:
        q = lambda t: self._conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]  # noqa: E731
        return {t: q(t) for t in ("blobs", "objects", "chain_entries", "decisions", "anchors")}


def hashlib_sha256(data: bytes) -> str:
    import hashlib

    return hashlib.sha256(data).hexdigest()
