"""B3.5 集团层 DoD 测试。

DoD：
- 真值 22 家集团 × 56 种写法的碎片化由集团层收拢：成员实体原样保留（不破坏性合并），
  集团实体聚合成 1 个；member_of 链接 match_kind='group'；
- 注册清单作为 RawEnvelope 证据入库，集团实体 source_refs 可回溯快照；
- 幂等：同清单重放不虚增集团版本；清单新增成员 → 集团升版本上链；
- 未命中成员别名显式列入 unresolved（不静默、不硬建）；
- B4 needs_for_group 聚合成员标的（去重）：强度/金额收拢，完整性三项全绿。
"""

from __future__ import annotations

import hashlib
import json

import pytest

from core.chain.anchors import LocalHmacAnchor
from core.store import Store
from face_b.entity import EntityResolver, GroupRegistryService
from face_b.entity.rules import normalize_name
from face_b.ingest import build_raw_envelope
from face_b.needs import NeedsService
from face_b.normalize import NormalizeService

T0 = "2026-12-08T07:00:00Z"


def _ingest_tender(norm: NormalizeService, doc: dict,
                   source_id: str = "ADGPG-tender-portal") -> str:
    data = json.dumps(doc, ensure_ascii=False, sort_keys=True).encode("utf-8")
    raw = build_raw_envelope(source_id, "api", data,
                             blob_ref="blob:sha256:" + hashlib.sha256(data).hexdigest(),
                             now=T0)
    rec = norm.ingest_raw(raw, data)
    assert rec["status"] in ("ok", "merged"), rec
    return rec["obj_id"]


def pipeline():
    store = Store(":memory:")
    norm = NormalizeService(store)
    resolver = EntityResolver(store)
    groups = GroupRegistryService(store, resolver)
    needs = NeedsService(store)
    return store, norm, resolver, groups, needs


# ----------------------------------------------------------------------

def test_group_consolidates_fragmented_members():
    """集成冒烟的真实场景：中国建筑 6 种写法散成多实体 → 集团层收拢成 1 个集团。"""
    store, norm, resolver, groups, needs = pipeline()
    t1 = _ingest_tender(norm, {"tender_id": "G-1", "title": "房建工程", "amount": "100.00",
                               "winner": "中国建筑"})
    t2 = _ingest_tender(norm, {"tender_id": "G-2", "title": "水务 EPC", "amount": "200.00",
                               "winner": "中国建筑 沙特 EL SEIF 联合体"})
    t3 = _ingest_tender(norm, {"tender_id": "G-3", "title": "港口房建", "buyer": "中建中东公司"})
    for tid in (t1, t2, t3):
        resolver.process_object(tid)
    n_entities_before = len(store._conn.execute(
        "SELECT DISTINCT obj_id FROM objects WHERE type='entity'").fetchall())

    rec = groups.ingest_and_build({"groups": [{
        "group": "中国建筑",
        "members": ["中国建筑", "中国建筑 沙特 EL SEIF 联合体", "中建中东公司"],
    }]})
    assert rec["created"] == 1 and rec["unresolved"] == []

    # 成员实体原样保留 + 1 个集团实体
    ents = store._conn.execute("SELECT DISTINCT obj_id FROM objects WHERE type='entity'").fetchall()
    assert len(ents) == n_entities_before + 1
    # 成员链接三挂，match_kind=group
    gid = groups._group_index[normalize_name("中国建筑")]
    links = [l for l in store.get_links(dst_obj_id=gid) if l["role"] == "member_of"]
    assert len(links) == 3 and all(l["match_kind"] == "group" for l in links)
    # 反查：成员 → 所属集团
    member_id = links[0]["src_obj_id"]
    assert groups.group_of(member_id) == [gid]
    assert set(groups.member_entities(gid)) == {l["src_obj_id"] for l in links}


def test_group_needs_aggregation_dedup_and_math():
    store, norm, resolver, groups, needs = pipeline()
    t1 = _ingest_tender(norm, {"tender_id": "N-1", "title": "变电站 EPC", "amount": "100.00",
                               "winner": "电建国际"})
    t2 = _ingest_tender(norm, {"tender_id": "N-2", "title": "光伏电站总承包", "amount": "200.00",
                               "winner": "中国电建 山东电建三公司"})
    for tid in (t1, t2):
        resolver.process_object(tid)
    # 两个成员实体（写法不同不合并）——碎片化场景
    groups.ingest_and_build({"groups": [{"group": "中国电建",
                                         "members": ["电建国际", "中国电建 山东电建三公司"]}]})
    gid = groups._group_index[normalize_name("中国电建")]

    out = needs.needs_for_group(gid)
    assert out["entity_kind"] == "group"
    assert len(out["tenders"]) == 2                      # 两成员标的都收拢
    assert out["sector_counts"] == {"电力EPC": 1, "新能源EPC": 1}
    # 强度聚合：电力(3) + 新能源(3) → ma/fx/settlement/trade 各 6
    mp = next(n for n in out["needs"] if n["line"] == "ma_project")
    assert mp["strength"] == 6
    # 金额聚合：USD 100+200 = 300.00 → 30000 minor；保函 8–15% = 2400–4500
    g = out["needs"][0]
    assert g["line"] == "guarantee"
    assert g["exposures"] == [{"currency": "USD", "est_low_minor": 2400, "est_high_minor": 4500}]
    assert out["amount_missing"] == 0
    # 集团层数 ≠ 成员层数（成员各自仍是单标的口径）
    member_out = needs.needs_for_entity(groups.member_entities(gid)[0])
    assert len(member_out["tenders"]) == 1


def test_idempotent_replay_and_member_update_versions():
    store, norm, resolver, groups, needs = pipeline()
    t1 = _ingest_tender(norm, {"tender_id": "I-1", "title": "电力工程", "winner": "A 施工局"})
    resolver.process_object(t1)

    reg = {"groups": [{"group": "中电集团", "members": ["A 施工局"]}]}
    r1 = groups.ingest_and_build(reg)
    gid = groups._group_index[normalize_name("中电集团")]
    v1 = store.get_object(gid)["version"]

    r2 = groups.ingest_and_build(reg)                     # 同清单重放
    assert r2["created"] == 0 and r2["bumped"] == 0 and r2["unchanged"] == 1
    assert store.get_object(gid)["version"] == v1

    r3 = groups.ingest_and_build({"groups": [{"group": "中电集团",
                                              "members": ["A 施工局", "B 安装公司"]}]})
    # B 尚无实体 → 只进 unresolved，成员集未变 → 集团不升版本
    assert r3["bumped"] == 0 and r3["unchanged"] == 1
    assert r3["unresolved"] == [{"group": "中电集团", "alias": "B 安装公司"}]
    assert store.get_object(gid)["version"] == v1

    # B 入库后再挂 → 成员集变更 → 集团升版本上链
    t2 = _ingest_tender(norm, {"tender_id": "I-2", "title": "安装工程", "winner": "B 安装公司"})
    resolver.process_object(t2)
    r4 = groups.ingest_and_build({"groups": [{"group": "中电集团",
                                              "members": ["A 施工局", "B 安装公司"]}]})
    assert r4["bumped"] == 1 and r4["unresolved"] == []
    assert store.get_object(gid)["version"] == v1 + 1     # 成员集变更 → 升版本
    # 两个版本的 obj_hash 都在链上
    hashes = {e.payload_hash for e in store.chain_entries()}
    assert store.get_object(gid, version=1)["obj_hash"] in hashes
    assert store.get_object(gid)["obj_hash"] in hashes


def test_unresolved_members_not_silently_linked():
    store, norm, resolver, groups, needs = pipeline()
    t1 = _ingest_tender(norm, {"tender_id": "U-1", "title": "工程", "winner": "真实存在公司"})
    resolver.process_object(t1)
    rec = groups.ingest_and_build({"groups": [
        {"group": "某集团", "members": ["真实存在公司", "从未见过的公司"]},
    ]})
    assert rec["unresolved"] == [{"group": "某集团", "alias": "从未见过的公司"}]
    gid = groups._group_index[normalize_name("某集团")]
    assert len(groups.member_entities(gid)) == 1          # 未命中的不硬挂


def test_register_evidence_chain_and_integrity():
    store, norm, resolver, groups, needs = pipeline()
    t1 = _ingest_tender(norm, {"tender_id": "E-1", "title": "EPC 工程", "amount": "100.00",
                               "winner": "总承包公司"})
    resolver.process_object(t1)
    groups.ingest_and_build({"groups": [{"group": "总承包集团", "members": ["总承包公司"]}]})
    gid = groups._group_index[normalize_name("总承包集团")]
    # 集团实体出处可回溯注册清单快照
    prov = store.get_provenance(gid)
    assert prov and all(p["source_id"] == "GroupRegister-manual" for p in prov)
    blob = json.loads(store.get_blob(f"blob:sha256:{prov[0]['snapshot_hash'].removeprefix('sha256:')}"))
    assert blob["groups"][0]["group"] == "总承包集团"
    # 完整性
    key = b"group-test-key-0123456789abcdef"
    store.seal_day(LocalHmacAnchor(key))
    report = store.verify_integrity(key)
    assert report["blobs_ok"] and report["chain_ok"] and report["anchor_ok"]


def test_group_name_may_share_member_name():
    """集团名与成员写法同名是台账常态（如「中国建筑」既是集团名又是成员别名）——
    集团层用独立命名空间，允许并存，成员实体不受影响。"""
    store, norm, resolver, groups, needs = pipeline()
    t1 = _ingest_tender(norm, {"tender_id": "C-1", "title": "工程", "winner": "同名公司"})
    resolver.process_object(t1)
    member_id = resolver.process_object(t1)["mentions"][0]["entity_id"]

    rec = groups.ingest_and_build({"groups": [{"group": "同名公司", "members": ["同名公司"]}]})
    assert rec["created"] == 1 and rec["unresolved"] == []
    gid = groups._group_index[normalize_name("同名公司")]
    assert gid != member_id                              # 两个实体并存
    assert groups.member_entities(gid) == [member_id]    # 成员挂进集团
    member = store.get_object(member_id)
    assert member["payload"].get("entity_kind", "operating") == "operating"  # 成员未被改写
    # 重启（新实例，索引从 Store 重建）后幂等重放
    groups2 = GroupRegistryService(store, resolver)
    r2 = groups2.ingest_and_build({"groups": [{"group": "同名公司", "members": ["同名公司"]}]})
    assert r2["unchanged"] == 1
