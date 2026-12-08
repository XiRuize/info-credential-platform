"""B3.5 实体父子层 —— 集团（group）实体 + 成员（member_of）链接，修写法级归并的碎片化。

背景（集成冒烟实测）：真值 22 家集团 × 56 种写法，写法级归并（逐字节规范化相同才合并）
只收拢 13 次、散成 149 个实体——「中国建筑」的 6 种写法散成多个实体。README B3 DoD 要求
「集团→合约方→执行主体三层」，本模块补**集团层**。

设计（fail-closed，不做破坏性合并）：
- 集团归并信号来自**人工核验清单**（如台账「集团归属」列整理出的注册文件），不做前缀
  猜测的自动归组——「XX国际」与「XX集团」是否同属一家，凭猜会错并污染证据链；
- 注册清单作为 RawEnvelope 证据入库（快照级可回溯），集团实体（type=entity,
  payload.entity_kind="group"）的 source_refs 指向该清单快照；
- 成员关系 = object_links（src=成员实体, role="member_of", dst=集团实体, match_kind="group"）；
- **成员实体原样保留**，集团层只做聚合——错归组可整体撤销，不污染成员层的写法级证据；
- 清单里找不到的成员别名 → 显式列入 unresolved 返回（不静默、不硬建）；
- 幂等：同清单重放不虚增集团版本；清单变更（新增成员）→ 集团实体升版本上链。
"""

from __future__ import annotations

import json
from typing import Any

from core.normalize import envelope as _env
from core.normalize import jcs, ulid
from face_b.ingest import build_raw_envelope
from face_b.entity.rules import normalize_name

REGISTER_SOURCE_ID = "GroupRegister-manual"     # 人工核验的集团归属清单
GROUP_KIND = "group"


class GroupRegistryService:
    def __init__(self, store, resolver):
        self.store = store
        self.resolver = resolver
        # 集团实体独立命名空间：集团名常与成员写法同名（如「中国建筑」既是集团名
        # 又是成员别名，规范化后必然撞名）——不能与成员层共用 resolver 的别名索引
        self._group_index: dict[str, str] = {}      # 集团名规范化形态 -> group entity_id
        self._rebuild_group_index()

    def _rebuild_group_index(self) -> None:
        rows = self.store._conn.execute(
            "SELECT DISTINCT obj_id FROM objects WHERE type='entity' AND payload LIKE '%\"entity_kind\":\"group\"%'"
        ).fetchall()
        for (obj_id,) in rows:
            obj = self.store.get_object(obj_id)
            self._group_index[normalize_name(obj["payload"]["canonical_name"])] = obj_id

    # ------------------------------------------------------------------
    def ingest_and_build(self, register: dict[str, Any]) -> dict[str, Any]:
        """注册清单入库（证据 Blob）+ 建集团实体 + 挂成员链接。幂等。

        register 格式：{"groups": [{"group": "中国建筑", "members": ["中国建筑", ...]}, ...]}
        """
        groups = register.get("groups")
        if not isinstance(groups, list) or not groups:
            raise ValueError("注册清单缺少 groups 数组（fail-closed）")
        for g in groups:
            if not g.get("group") or not isinstance(g.get("members"), list) or not g["members"]:
                raise ValueError(f"集团定义不完整: {g!r}")

        # 清单原文进 Blob（快照级证据）；集团实体的 source_refs 指向它
        data = json.dumps(register, ensure_ascii=False, sort_keys=True).encode("utf-8")
        raw = build_raw_envelope(
            REGISTER_SOURCE_ID, "browser", data,
            blob_ref=self.store.put_blob(data),
            now=None,
        )
        reg_ref = {"raw_id": raw["raw_id"], "snapshot_hash": raw["content_hash"]}

        created, bumped, unchanged, unresolved, member_links = 0, 0, 0, [], 0
        for g in groups:
            group_name = str(g["group"]).strip()
            member_norms = [n for n in (normalize_name(m) for m in g["members"]) if n]
            member_ids: dict[str, str] = {}     # norm -> entity_id（去重）
            alias_surface: dict[str, str] = {}  # entity_id -> 命中的别名表面形态
            for alias, norm in zip(g["members"], member_norms):
                eid = self.resolver._alias_index.get(norm)
                if eid is None:
                    unresolved.append({"group": group_name, "alias": alias})
                    continue
                member_ids[norm] = eid
                alias_surface.setdefault(eid, str(alias).strip())

            if not member_ids:
                unresolved.append({"group": group_name, "alias": "(全部成员未命中)"})
                continue

            result = self._ensure_group(group_name, sorted(member_ids.values()), reg_ref)
            if result["action"] == "created":
                created += 1
            elif result["action"] == "versioned":
                bumped += 1
            else:
                unchanged += 1

            # 成员链接（src=成员最新版本, dst=集团最新版本；同键幂等）
            group = self.store.get_object(result["entity_id"])
            for norm, eid in member_ids.items():
                member = self.store.get_object(eid)
                self.store.add_link(eid, member["version"], "member_of",
                                    result["entity_id"], group["version"],
                                    alias_surface[eid], match_kind="group")
                member_links += 1

        return {"groups_in_register": len(groups), "created": created, "bumped": bumped,
                "unchanged": unchanged, "member_links": member_links,
                "unresolved": unresolved, "register_raw_id": raw["raw_id"]}

    # ------------------------------------------------------------------
    def _ensure_group(self, group_name: str, member_ids: list[str],
                      reg_ref: dict[str, str]) -> dict[str, Any]:
        """建/更新集团实体（集团命名空间独立于成员层）。成员集有变才升版本（幂等）。"""
        norm = normalize_name(group_name)
        existing = self._group_index.get(norm)
        if existing is not None:
            obj = self.store.get_object(existing)
            if obj["payload"].get("member_ids") == member_ids:
                return {"entity_id": existing, "action": "noop", "version": obj["version"]}
            payload = {**obj["payload"], "member_ids": member_ids,
                       "aliases": sorted({*obj["payload"]["aliases"], group_name})}
            version = obj["version"] + 1
            action = "versioned"
            all_refs = self._merge_refs(existing, reg_ref)
        else:
            existing = ulid.new_id()
            payload = {
                "canonical_name": group_name,
                "aliases": [group_name],
                "countries": [],
                "entity_kind": GROUP_KIND,
                "member_ids": member_ids,
            }
            version, action = 1, "created"
            self._group_index[norm] = existing
            all_refs = [reg_ref]

        confidence, koujing = "medium", {"kind": "other", "detail": "集团实体（人工核验清单归组）"}
        canonical = {
            "obj_id": existing, "type": "entity", "version": version,
            "koujing": koujing, "confidence": confidence,
            "source_refs": [{"raw_id": r["raw_id"], "snapshot_hash": r["snapshot_hash"]}
                            for r in all_refs],
            "payload": payload,
        }
        _env.validate_against_schema(canonical, "canonical_object.schema.json")
        written = self.store.put_object(obj_id=existing, obj_type="entity", payload=payload,
                                        confidence=confidence, koujing=koujing)
        for r in all_refs:
            self.store.add_provenance(existing, written["version"],
                                      r["raw_id"], REGISTER_SOURCE_ID, r["snapshot_hash"])
        self.store.append_chain(written["obj_hash"])
        return {"entity_id": existing, "action": action, "version": written["version"]}

    def _merge_refs(self, entity_id: str,
                    reg_ref: dict[str, str]) -> list[dict[str, str]]:
        merged = {reg_ref["snapshot_hash"]: reg_ref}
        for p in self.store.get_provenance(entity_id):
            merged.setdefault(p["snapshot_hash"],
                              {"raw_id": p["raw_id"], "snapshot_hash": p["snapshot_hash"]})
        return sorted(merged.values(), key=lambda x: x["snapshot_hash"])

    # ------------------------------------------------------------------
    def member_entities(self, group_entity_id: str) -> list[str]:
        """集团 → 成员实体 ID 列表（取最新版本的 member_ids payload）。"""
        obj = self.store.get_object(group_entity_id)
        if obj["payload"].get("entity_kind") != GROUP_KIND:
            raise ValueError(f"不是集团实体: {group_entity_id}")
        return list(obj["payload"].get("member_ids", []))

    def group_of(self, member_entity_id: str) -> list[str]:
        """成员 → 所属集团实体 ID 列表（member_of 链接的 dst）。"""
        return sorted({l["dst_obj_id"] for l in self.store.get_links(src_obj_id=member_entity_id)
                       if l["role"] == "member_of"})
