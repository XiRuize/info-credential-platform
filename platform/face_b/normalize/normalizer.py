"""归一服务 —— ingest_raw / ingest_batch，接 Store（对象区 + 链区 + provenance）。

每条 raw 的处理结果四态：
  ok          新对象（v1），上链
  merged      已有对象，新源印证 → 升版本，新 obj_hash 上链
  duplicate   同一 raw（snapshot_hash 已在出处）→ 幂等跳过
  quarantined 解析失败 → 隔离区，原文保留（blob 不丢）
"""

from __future__ import annotations

import json
from typing import Any

from core.normalize import envelope as _env
from core.normalize import jcs, ulid
from face_b.normalize.rules import (
    MINOR_UNITS, confidence_grade, confidence_score, identity_fingerprint, judge_koujing,
)


class NormalizeService:
    def __init__(self, store):
        self.store = store
        self._fingerprint_index: dict[str, str] = {}   # fingerprint -> obj_id
        self.quarantine: list[dict[str, Any]] = []     # 隔离区（原文在 blob，不丢）
        self._processed: list[dict[str, Any]] = []     # 台账标注结果（DoD：全量标注）
        self._rebuild_index()

    def _rebuild_index(self) -> None:
        """从 Store 重建去重索引（幂等不依赖内存态：服务重启后重放仍判重）。"""
        rows = self.store._conn.execute(
            "SELECT DISTINCT obj_id FROM objects"
        ).fetchall()
        for (obj_id,) in rows:
            obj = self.store.get_object(obj_id)
            fp = identity_fingerprint(obj["type"], obj["payload"])
            self._fingerprint_index[fp] = obj_id

    # ------------------------------------------------------------------
    def ingest_raw(self, raw: dict[str, Any], data: bytes) -> dict[str, Any]:
        """处理一条 RawEnvelope + 原始字节。"""
        # 1. 原文先进 Blob 区（无论后面成不成对象，原文保留不丢）
        blob_ref = self.store.put_blob(data)

        # 2. 解析；失败 → 隔离区
        try:
            doc = json.loads(data.decode("utf-8"))
            if not isinstance(doc, dict):
                raise ValueError("顶层不是 JSON 对象")
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as e:
            return self._quarantine(raw, blob_ref, f"解析失败: {e}")

        payload, missing = self._normalize_fields(doc)
        obj_type = "tender"  # B2 首版只做标的；公告/企业随 B3 实体层扩展
        koujing = judge_koujing(payload)
        fingerprint = identity_fingerprint(obj_type, payload)

        # 3. 去重 / 合并
        obj_id = self._fingerprint_index.get(fingerprint)
        provenance = self.store.get_provenance(obj_id) if obj_id else []
        if any(p["snapshot_hash"] == raw["content_hash"] for p in provenance):
            obj = self.store.get_object(obj_id)
            return self._annotate(raw, "duplicate", obj_id=obj_id,
                                  confidence=obj["confidence"], koujing=obj["koujing"],
                                  detail="同一快照已在出处，幂等跳过")

        if obj_id is None:
            obj_id = ulid.new_id()
            refs = [self._ref(raw)]
            known_sources: set[str] = set()
        else:
            refs_map: dict[tuple[str, str], dict[str, str]] = {}
            known_sources: set[str] = set()
            for p in provenance:
                refs_map[(p["raw_id"], p["snapshot_hash"])] = self._ref(p["raw_id"], p["snapshot_hash"])
                known_sources.add(p["source_id"])
            refs_map[(raw["raw_id"], raw["content_hash"])] = self._ref(raw)
            refs = list(refs_map.values())

        # 4. 置信度（多源加分按独立源数）
        n_sources = len(known_sources | {raw["source_id"]})
        score = confidence_score(raw["source_id"], raw["channel_tier"], payload, source_count=n_sources)
        confidence = confidence_grade(score)

        # 5. 构造 CanonicalObject（schema 校验 fail-closed）→ 落库 → 出处登记 → 上链
        canonical = {
            "obj_id": obj_id,
            "type": obj_type,
            "version": 1,
            "koujing": koujing,
            "confidence": confidence,
            "source_refs": refs,
            "payload": payload,
        }
        _env.validate_against_schema(canonical, "canonical_object.schema.json")
        written = self.store.put_object(
            obj_id=obj_id, obj_type=obj_type, payload=payload,
            confidence=confidence, koujing=koujing,
        )
        version = written["version"]
        # 只登记本条 raw 的出处（旧出处已在旧版本下，不重复登记）
        self.store.add_provenance(obj_id, version, raw["raw_id"],
                                  raw["source_id"], raw["content_hash"])
        self.store.append_chain(written["obj_hash"])

        self._fingerprint_index[fingerprint] = obj_id
        status = "ok" if version == 1 else "merged"
        return self._annotate(raw, status, obj_id=obj_id, version=version,
                              obj_hash=written["obj_hash"], confidence=confidence,
                              koujing=koujing, sources=n_sources)

    # ------------------------------------------------------------------
    def ingest_batch(self, items: list[tuple[dict[str, Any], bytes]]) -> dict[str, Any]:
        """批量入库（台账全量）。逐条标注口径，结果在 self._processed。"""
        counts = {"ok": 0, "merged": 0, "duplicate": 0, "quarantined": 0}
        for raw, data in items:
            r = self.ingest_raw(raw, data)
            counts[r["status"]] += 1
        return {
            **counts,
            "total": len(items),
            "annotated": len(self._processed),
            "objects": len(self._fingerprint_index),
            "quarantine_size": len(self.quarantine),
        }

    # ------------------------------------------------------------------
    def _normalize_fields(self, doc: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
        """门户字段 → 归一字段。金额按币种换整数最小单位；缺失单列不补零。"""
        payload: dict[str, Any] = {}
        for key in ("title", "country", "currency"):
            if doc.get(key) is not None:
                payload[key] = doc[key]
        # 业务外键保留（去重身份指纹依赖它）
        for key in ("tender_id", "external_id"):
            if doc.get(key) is not None:
                payload[key] = doc[key]
                break
        # 提及字段透传（B3 实体解析的结构化输入；名字原文形态不在此层改写）
        for key in ("buyer", "winner", "supplier", "contractor"):
            if doc.get(key) is not None:
                payload[key] = doc[key]
        if doc.get("amount") is not None:
            currency = doc.get("currency", "USD")
            decimals = MINOR_UNITS.get(currency, 2)
            payload["amount_minor"] = int(round(float(doc["amount"]) * 10 ** decimals))
        # 状态进口径判定（judge_koujing 内部消费并弹出）
        payload["_status_raw"] = doc.get("status") or doc.get("state")
        return payload, []

    @staticmethod
    def _ref(raw_or_id, snapshot_hash=None) -> dict[str, str]:
        if snapshot_hash is None:
            return {"raw_id": raw_or_id["raw_id"], "snapshot_hash": raw_or_id["content_hash"]}
        return {"raw_id": raw_or_id, "snapshot_hash": snapshot_hash}

    def _quarantine(self, raw: dict[str, Any], blob_ref: str, error: str) -> dict[str, Any]:
        item = {
            "raw_id": raw["raw_id"], "source_id": raw["source_id"],
            "blob_ref": blob_ref, "error": error,
        }
        self.quarantine.append(item)
        return self._annotate(raw, "quarantined", detail=error, blob_ref=blob_ref)

    def _annotate(self, raw: dict[str, Any], status: str, **extra) -> dict[str, Any]:
        record = {
            "raw_id": raw["raw_id"], "source_id": raw["source_id"],
            "tier": raw["channel_tier"], "status": status, **extra,
        }
        self._processed.append(record)
        return record
