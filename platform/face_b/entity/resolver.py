"""B3 实体解析服务 —— 从 tender 对象抽取提及（buyer/winner/...），解析成 entity 对象。

设计要点（与 B2 归一同构，复用 Store 三区 + 链）：
- 实体也是 CanonicalObject（type="entity"），版本化、obj_hash 上链；
- 证据：实体的 source_refs 取自提及它的 tender 的出处（raw 快照级，可回溯到 L1）；
- 提及关系落 object_links（src=tender, role, dst=entity, alias_used, match_kind）；
- 合并 fail-closed：只有规范化后逐字节相同才自动合并；灰带 → 人工复核队列；
  人工确认走 Store.commit_decision（决策 + 证据 Blob + 审计同事务，与 A2 闸门同构）；
- 幂等：索引从 Store 重建（重启不漂移）；同 tender 重放不虚增版本；
- 索引从 Store 重建时不重建复核队列（复核是人工态，持久化由 decisions 承担）。
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from core.normalize import jcs, ulid
from core.normalize import envelope as _env
from face_b.entity.rules import MENTION_ROLES, entity_confidence, merge_decision, normalize_name


def _utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class EntityResolver:
    def __init__(self, store):
        self.store = store
        self._alias_index: dict[str, str] = {}      # 别名规范化形态 -> entity_id
        self.review_queue: list[dict[str, Any]] = []
        self._rebuild_index()

    def _rebuild_index(self) -> None:
        """从 Store 重建别名索引（对象区按 type=entity 全扫，取最新版本）。"""
        rows = self.store._conn.execute(
            "SELECT obj_id FROM objects WHERE type = 'entity' GROUP BY obj_id"
        ).fetchall()
        for (obj_id,) in rows:
            obj = self.store.get_object(obj_id)
            for alias in obj["payload"].get("aliases", []):
                self._alias_index[normalize_name(alias)] = obj_id

    # ------------------------------------------------------------------
    def process_object(self, tender_obj_id: str) -> dict[str, Any]:
        """处理一个 tender 对象：抽取提及 → 解析 → 实体落库/升版本 → 提及链接。"""
        tender = self.store.get_object(tender_obj_id)
        t_refs = self.store.get_provenance(tender_obj_id)   # 实体证据 = tender 出处
        result = {"tender_obj_id": tender_obj_id, "mentions": []}
        for role in MENTION_ROLES:
            name = tender["payload"].get(role)
            if not name:
                continue
            outcome = self._resolve_mention(tender, role, name, t_refs)
            result["mentions"].append({"role": role, "name": name, **outcome})
        return result

    # ------------------------------------------------------------------
    def _resolve_mention(self, tender: dict, role: str, name: str, t_refs: list[dict]) -> dict:
        norm = normalize_name(name)
        if not norm:
            return {"status": "unresolvable", "detail": "名称规范化后为空，无法解析"}

        kind, entity_id, score = merge_decision(norm, self._alias_index)

        if kind == "exact":
            ent_id = entity_id
        elif kind == "review":
            ent_id = ""   # 灰带不自动动：进复核队列，不建链接、不建实体
            self._enqueue_review(tender, role, name, norm, entity_id, score)
            return {"status": "review", "review_id": self.review_queue[-1]["review_id"],
                    "candidate_entity_id": entity_id, "score": round(score, 4)}
        else:
            ent_id = self._create_entity(name, norm, tender, role, t_refs)

        bump = self._bump_entity(ent_id, name, tender, t_refs)
        self.store.add_link(tender["obj_id"], tender["version"], role,
                            ent_id, bump["version"], name, match_kind="exact")
        return {"status": "linked", "entity_id": ent_id, "entity_version": bump["version"],
                "action": bump["action"]}

    # ------------------------------------------------------------------
    def _create_entity(self, name: str, norm: str, tender: dict, role: str,
                       t_refs: list[dict]) -> str:
        """新建实体 v1：canonical_name + 首别名 + 证据出处 + 上链。"""
        entity_id = ulid.new_id()
        payload = {
            "canonical_name": name,
            "aliases": [name],
            "countries": sorted({tender["payload"]["country"]} if tender["payload"].get("country") else set()),
            "first_seen_role": role,
        }
        confidence = entity_confidence(t_refs)
        koujing = {"kind": "other", "detail": "实体对象，无业务生命周期状态"}
        canonical = {
            "obj_id": entity_id, "type": "entity", "version": 1,
            "koujing": koujing, "confidence": confidence,
            "source_refs": [{"raw_id": r["raw_id"], "snapshot_hash": r["snapshot_hash"]} for r in t_refs],
            "payload": payload,
        }
        _env.validate_against_schema(canonical, "canonical_object.schema.json")
        written = self.store.put_object(obj_id=entity_id, obj_type="entity",
                                        payload=payload, confidence=confidence, koujing=koujing)
        for r in t_refs:
            self.store.add_provenance(entity_id, written["version"],
                                      r["raw_id"], r["source_id"], r["snapshot_hash"])
        self.store.append_chain(written["obj_hash"])
        self._alias_index[norm] = entity_id
        return entity_id

    def _bump_entity(self, entity_id: str, alias: str, tender: dict,
                     t_refs: list[dict]) -> dict:
        """命中已有实体：证据/别名/国家有新增才升版本（幂等：无新增则原样）。"""
        obj = self.store.get_object(entity_id)
        payload = obj["payload"]
        known_norms = {normalize_name(a) for a in payload["aliases"]}
        norm = normalize_name(alias)

        new_sources = {r["snapshot_hash"] for r in t_refs} - {
            p["snapshot_hash"] for p in self.store.get_provenance(entity_id)
        }
        country = tender["payload"].get("country")
        # 新规范化形态或同形态的新表面写法（文档里的真实用名形态，值得留痕）都算新别名
        new_alias = norm not in known_norms or alias not in set(payload["aliases"])
        new_country = bool(country) and country not in payload.get("countries", [])
        if not new_sources and not new_alias and not new_country:
            return {"version": obj["version"], "action": "noop"}

        if new_alias:
            payload = {**payload, "aliases": sorted({*payload["aliases"], alias})}
        if new_country:
            payload = {**payload, "countries": sorted({*payload.get("countries", []), country})}

        # 内部证据形态带 source_id（置信度计算需要）；写库的 source_refs 只留 raw_id+snapshot_hash
        merged: dict[str, dict[str, str]] = {}
        for r in t_refs:
            merged[r["snapshot_hash"]] = {"raw_id": r["raw_id"], "source_id": r["source_id"],
                                          "snapshot_hash": r["snapshot_hash"]}
        for r in self.store.get_provenance(entity_id):
            merged.setdefault(r["snapshot_hash"],
                              {"raw_id": r["raw_id"], "source_id": r["source_id"],
                               "snapshot_hash": r["snapshot_hash"]})
        all_evidence = sorted(merged.values(), key=lambda x: x["snapshot_hash"])
        ref_only = [{"raw_id": e["raw_id"], "snapshot_hash": e["snapshot_hash"]}
                    for e in all_evidence]
        confidence = entity_confidence(all_evidence)
        koujing = obj["koujing"]
        canonical = {
            "obj_id": entity_id, "type": "entity", "version": obj["version"] + 1,
            "koujing": koujing, "confidence": confidence,
            "source_refs": ref_only, "payload": payload,
        }
        _env.validate_against_schema(canonical, "canonical_object.schema.json")
        written = self.store.put_object(obj_id=entity_id, obj_type="entity", payload=payload,
                                        confidence=confidence, koujing=koujing)
        for r in t_refs:
            self.store.add_provenance(entity_id, written["version"],
                                      r["raw_id"], r["source_id"], r["snapshot_hash"])
        self.store.append_chain(written["obj_hash"])
        self._alias_index[norm] = entity_id
        return {"version": written["version"],
                "action": "versioned" if new_alias or new_country else "evidence_only"}

    # ------------------------------------------------------------------
    def _enqueue_review(self, tender: dict, role: str, name: str, norm: str,
                        candidate_id: str, score: float) -> str:
        review_id = ulid.new_id()
        self.review_queue.append({
            "review_id": review_id,
            "alias": name, "alias_norm": norm,
            "candidate_entity_id": candidate_id,
            "score": round(score, 4),
            "tender_obj_id": tender["obj_id"], "tender_version": tender["version"],
            "role": role,
            "created_at": _utc(),
            "resolved": False,
        })
        return review_id

    def resolve_review(self, review_id: str, entity_id: str | None, reviewer: str) -> dict:
        """人工处置复核项，两种出路（A2 闸门同构：决策 + 证据同事务）：
        - entity_id 给定（且必须是候选实体）→ 归并：别名并入该实体、补提及链接；
        - entity_id=None → 判 distinct：据复核别名新建实体、补提及链接。
        """
        review = next((r for r in self.review_queue
                       if r["review_id"] == review_id and not r["resolved"]), None)
        if review is None:
            raise KeyError(f"复核项不存在或已解决: {review_id}")
        if entity_id is not None and entity_id != review["candidate_entity_id"]:
            raise ValueError(f"实体 {entity_id} 不在该复核项候选集内（fail-closed）")

        decision = {
            "kind": "entity_resolution_confirm",
            "review_id": review_id,
            "entity_id": entity_id or "(distinct)",
            "alias": review["alias"],
            "alias_norm": review["alias_norm"],
            "role": review["role"],
            "tender_obj_id": review["tender_obj_id"],
            "reviewer": reviewer,
            "decided_at": _utc(),
        }
        evidence = jcs.canonicalize_bytes(review)
        rec = self.store.commit_decision(decision, evidence)

        tender = self.store.get_object(review["tender_obj_id"])
        t_refs = self.store.get_provenance(review["tender_obj_id"])
        if entity_id is None:
            ent_id = self._create_entity(review["alias"], review["alias_norm"],
                                         tender, review["role"], t_refs)
            version, action = 1, "created"
        else:
            bump = self._bump_entity(entity_id, review["alias"], tender, t_refs)
            ent_id, version = entity_id, bump["version"]
        self.store.add_link(tender["obj_id"], tender["version"], review["role"],
                            ent_id, version, review["alias"], match_kind="review")

        review["resolved"] = True
        review["decision_id"] = rec["decision_id"]
        review["entity_id"] = ent_id
        return {"review_id": review_id, "decision_id": rec["decision_id"],
                "entity_id": ent_id, "entity_version": version}
