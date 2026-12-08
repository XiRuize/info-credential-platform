"""B3 实体解析 DoD 测试。

DoD：
- 同一公司的不同名称写法（规范化后逐字节相同）自动合并为单实体，别名留痕；
- 相似但不同公司不误合（错新建可逆、错合并难逆 → 宁可两立）；
- 灰带相似（≥0.80 且非精确）不自动动 → 进人工复核队列，人工确认走决策证据同事务；
- 幂等：同 tender 重放不虚增实体版本；索引从 Store 重建后合并行为不漂移；
- 多源证据提升实体置信度，每个实体版本 obj_hash 上链；全链完整性可验。
"""

from __future__ import annotations

import hashlib
import json

import pytest

from core.chain import HashChain
from core.chain.anchors import LocalHmacAnchor
from core.store import Store
from face_b.entity import EntityResolver, REVIEW_BAND_MIN, normalize_name, similarity
from face_b.ingest import build_raw_envelope
from face_b.normalize import NormalizeService

T0 = "2026-12-04T07:00:00Z"


def _raw(source_id: str, tier: str, doc: dict) -> tuple[dict, bytes]:
    data = json.dumps(doc, ensure_ascii=False, sort_keys=True).encode("utf-8")
    raw = build_raw_envelope(
        source_id, tier, data,
        blob_ref="blob:sha256:" + hashlib.sha256(data).hexdigest(),
        now=T0,
    )
    return raw, data


def make_tender(norm: NormalizeService, doc: dict,
                source_id: str = "ADGPG-tender-portal", tier: str = "api") -> str:
    """入库一条 tender，返回 obj_id。"""
    raw, data = _raw(source_id, tier, doc)
    rec = norm.ingest_raw(raw, data)
    assert rec["status"] in ("ok", "merged"), rec
    return rec["obj_id"]


def fresh() -> tuple[Store, NormalizeService, EntityResolver]:
    store = Store(":memory:")
    norm = NormalizeService(store)
    return store, norm, EntityResolver(store)


# ----------------------------------------------------------------------
# 1. 精确合并：同一公司的多种写法 → 单实体 + 别名留痕
# ----------------------------------------------------------------------

def test_exact_merge_single_entity():
    store, norm, resolver = fresh()
    t1 = make_tender(norm, {"tender_id": "T-1", "title": "Grid upgrade",
                            "country": "AE", "buyer": "Huawei Technologies Co., Ltd."})
    t2 = make_tender(norm, {"tender_id": "T-2", "title": "Grid phase 2",
                            "country": "AE", "buyer": "HUAWEI TECHNOLOGIES CO., LTD"})
    t3 = make_tender(norm, {"tender_id": "T-3", "title": "Grid phase 3",
                            "country": "SA", "buyer": "Huawei Technologies Co Ltd"})

    for tid in (t1, t2, t3):
        r = resolver.process_object(tid)
        assert r["mentions"][0]["status"] == "linked"

    entities = store._conn.execute(
        "SELECT DISTINCT obj_id FROM objects WHERE type='entity'").fetchall()
    assert len(entities) == 1
    ent = store.get_object(entities[0][0])
    assert len(ent["payload"]["aliases"]) == 3          # 三种表面写法全部留痕
    assert set(ent["payload"]["countries"]) == {"AE", "SA"}
    # 三条提及链接，均为 exact
    links = store.get_links(dst_obj_id=ent["obj_id"])
    assert len(links) == 3 and all(l["match_kind"] == "exact" for l in links)


def test_exact_merge_chinese_legal_suffixes():
    store, norm, resolver = fresh()
    assert normalize_name("华为技术有限公司") == "华为技术"
    assert normalize_name("华为技术股份有限公司") == "华为技术"
    t1 = make_tender(norm, {"tender_id": "C-1", "title": "中标公告", "buyer": "华为技术有限公司"})
    t2 = make_tender(norm, {"tender_id": "C-2", "title": "中标公告", "buyer": "华为技术股份有限公司"})
    resolver.process_object(t1)
    r2 = resolver.process_object(t2)
    assert r2["mentions"][0]["status"] == "linked"
    # 新表面写法（同规范化）记入别名 → 升版本 v2
    assert r2["mentions"][0]["entity_version"] == 2
    assert len(store._conn.execute(
        "SELECT DISTINCT obj_id FROM objects WHERE type='entity'").fetchall()) == 1


# ----------------------------------------------------------------------
# 2. 不同公司不误合（相似度低于灰带 → 新建，不并入）
# ----------------------------------------------------------------------

def test_distinct_companies_not_merged():
    store, norm, resolver = fresh()
    assert similarity(normalize_name("中国电力国际发展有限公司"),
                      normalize_name("中国电力建设集团有限公司")) < REVIEW_BAND_MIN
    t1 = make_tender(norm, {"tender_id": "D-1", "title": "招标", "buyer": "中国电力国际发展有限公司"})
    t2 = make_tender(norm, {"tender_id": "D-2", "title": "招标", "buyer": "中国电力建设集团有限公司"})
    r1 = resolver.process_object(t1)
    r2 = resolver.process_object(t2)
    assert r1["mentions"][0]["status"] == "linked"
    assert r2["mentions"][0]["status"] == "linked"
    assert r1["mentions"][0]["entity_id"] != r2["mentions"][0]["entity_id"]
    assert len(store._conn.execute(
        "SELECT DISTINCT obj_id FROM objects WHERE type='entity'").fetchall()) == 2


# ----------------------------------------------------------------------
# 3. 灰带 → 人工复核（fail-closed：不自动合并、不自动新建）
# ----------------------------------------------------------------------

def test_review_band_no_auto_merge():
    store, norm, resolver = fresh()
    assert REVIEW_BAND_MIN <= similarity(
        normalize_name("Abu Dhabi National Energy Company"),
        normalize_name("Abu Dhabi National Oil Company")) < 1.0
    t1 = make_tender(norm, {"tender_id": "R-1", "title": "Tender A",
                            "buyer": "Abu Dhabi National Oil Company"})
    t2 = make_tender(norm, {"tender_id": "R-2", "title": "Tender B",
                            "buyer": "Abu Dhabi National Energy Company"})
    resolver.process_object(t1)
    r2 = resolver.process_object(t2)
    assert r2["mentions"][0]["status"] == "review"
    # 只有一个实体（第二个不自动建、不自动并），且 t2 无提及链接
    assert len(store._conn.execute(
        "SELECT DISTINCT obj_id FROM objects WHERE type='entity'").fetchall()) == 1
    assert store.get_links(src_obj_id=t2) == []
    assert len(resolver.review_queue) == 1


def test_review_resolve_merge_to_candidate():
    store, norm, resolver = fresh()
    t1 = make_tender(norm, {"tender_id": "M-1", "title": "Tender A",
                            "buyer": "Abu Dhabi National Oil Company"})
    # 手误形态：同实体但规范化不同（灰带）
    t2 = make_tender(norm, {"tender_id": "M-2", "title": "Tender B",
                            "buyer": "Abu Dhabi National Oil Companyy"})
    resolver.process_object(t1)
    r2 = resolver.process_object(t2)
    assert r2["mentions"][0]["status"] == "review"
    review_id = r2["mentions"][0]["review_id"]
    candidate = r2["mentions"][0]["candidate_entity_id"]

    rec = resolver.resolve_review(review_id, candidate, reviewer="operator-1")
    # 决策 + 证据落库（同事务），审计可查
    assert store.get_decision(rec["decision_id"])["blob_ref"].startswith("blob:sha256:")
    audit = store._conn.execute(
        "SELECT COUNT(*) FROM audit_log WHERE action='decision.commit'").fetchone()[0]
    assert audit == 1
    # 别名并入被选实体（升版本上链）+ review 链接补上
    ent = store.get_object(candidate)
    assert "Abu Dhabi National Oil Companyy" in ent["payload"]["aliases"]
    links = store.get_links(src_obj_id=t2)
    assert len(links) == 1 and links[0]["match_kind"] == "review"
    # 已解决的复核项不可重复处置
    with pytest.raises(KeyError):
        resolver.resolve_review(review_id, candidate, reviewer="operator-1")


def test_review_resolve_distinct_and_candidate_only_fail_closed():
    store, norm, resolver = fresh()
    t1 = make_tender(norm, {"tender_id": "F-1", "title": "Tender A",
                            "buyer": "Abu Dhabi National Oil Company"})
    t2 = make_tender(norm, {"tender_id": "F-2", "title": "Tender B",
                            "buyer": "Abu Dhabi National Energy Company"})
    resolver.process_object(t1)
    r2 = resolver.process_object(t2)
    rid = r2["mentions"][0]["review_id"]
    candidate = r2["mentions"][0]["candidate_entity_id"]

    # 候选集之外不得归并（fail-closed）
    with pytest.raises(ValueError):
        resolver.resolve_review(rid, "01ARZ3NDEKTSV4RRFFQ69G5FAV", reviewer="op")

    # 人工判为「实为不同实体」→ 据复核别名新建实体 + review 链接
    rec = resolver.resolve_review(rid, None, reviewer="op")
    assert rec["entity_id"] != candidate
    assert len(store._conn.execute(
        "SELECT DISTINCT obj_id FROM objects WHERE type='entity'").fetchall()) == 2
    links = store.get_links(src_obj_id=t2)
    assert links[0]["match_kind"] == "review" and links[0]["dst_obj_id"] == rec["entity_id"]


# ----------------------------------------------------------------------
# 4. 幂等与重启
# ----------------------------------------------------------------------

def test_idempotent_replay_no_version_inflation():
    store, norm, resolver = fresh()
    t1 = make_tender(norm, {"tender_id": "I-1", "title": "Tender", "buyer": "华为技术有限公司"})
    first = resolver.process_object(t1)
    again = resolver.process_object(t1)  # 同 tender 重放
    ent_id = first["mentions"][0]["entity_id"]
    v1 = first["mentions"][0]["entity_version"]
    assert again["mentions"][0]["action"] == "noop"
    assert again["mentions"][0]["entity_version"] == v1
    # 同键链接不重复
    assert len(store.get_links(src_obj_id=t1)) == 1
    # 链上 payload_hash 无重复（实体未被重复上链）
    entries = store.chain_entries()
    assert len({e.payload_hash for e in entries}) == len(entries)
    assert store.get_object(ent_id)["version"] == v1


def test_rebuild_index_after_restart():
    store, norm, resolver = fresh()
    t1 = make_tender(norm, {"tender_id": "S-1", "title": "Tender", "buyer": "华为技术有限公司"})
    resolver.process_object(t1)
    # 「重启」：新实例，索引从 Store 重建
    resolver2 = EntityResolver(store)
    t2 = make_tender(norm, {"tender_id": "S-2", "title": "Tender 2",
                            "buyer": "华为技术股份有限公司"})
    r = resolver2.process_object(t2)
    assert r["mentions"][0]["status"] == "linked"       # 不漂移成新实体
    assert len(store._conn.execute(
        "SELECT DISTINCT obj_id FROM objects WHERE type='entity'").fetchall()) == 1


# ----------------------------------------------------------------------
# 5. 多源证据 → 置信度升级；每版本 obj_hash 上链；全链完整性可验
# ----------------------------------------------------------------------

def test_multisource_confidence_and_chain_integrity():
    store, norm, resolver = fresh()
    t1 = make_tender(norm, {"tender_id": "X-1", "title": "Tender", "buyer": "Company A Ltd"},
                      source_id="WB-procnotices", tier="api")
    r1 = resolver.process_object(t1)
    ent_id = r1["mentions"][0]["entity_id"]
    assert store.get_object(ent_id)["confidence"] == "medium"   # 0.75 单源

    t2 = make_tender(norm, {"tender_id": "X-2", "title": "Tender 2", "buyer": "COMPANY A LTD"},
                     source_id="ADGPG-tender-portal", tier="api")
    r2 = resolver.process_object(t2)
    assert r2["mentions"][0]["action"] in ("evidence_only", "versioned")
    ent = store.get_object(ent_id)
    assert ent["confidence"] == "high"                          # max(0.85) + 0.07 = 0.92
    assert ent["version"] == 2

    # 两个版本的 obj_hash 都在链上
    v1 = store.get_object(ent_id, version=1)
    hashes = {e.payload_hash for e in store.chain_entries()}
    assert v1["obj_hash"] in hashes and ent["obj_hash"] in hashes

    # 全链完整性（锚定后三项全绿）
    anchor_key = b"entity-test-anchor-key-0123456789ab"
    anchor = LocalHmacAnchor(anchor_key)
    store.seal_day(anchor)
    report = store.verify_integrity(anchor_key)
    assert report["blobs_ok"] and report["chain_ok"] and report["anchor_ok"]
    ok, _ = HashChain.verify(store.chain_entries())
    assert ok


# ----------------------------------------------------------------------
# 6. 角色区分与链接检索
# ----------------------------------------------------------------------

def test_roles_and_link_retrieval():
    store, norm, resolver = fresh()
    t1 = make_tender(norm, {"tender_id": "L-1", "title": "Tender",
                            "buyer": "Ministry of Energy",
                            "winner": "Contractor One LLC"})
    r = resolver.process_object(t1)
    by_role = {m["role"]: m for m in r["mentions"]}
    assert by_role["buyer"]["entity_id"] != by_role["winner"]["entity_id"]
    links = {l["role"]: l for l in store.get_links(src_obj_id=t1)}
    assert links["buyer"]["alias_used"] == "Ministry of Energy"
    assert links["winner"]["dst_obj_id"] == by_role["winner"]["entity_id"]
    ent_side = store.get_links(dst_obj_id=by_role["buyer"]["entity_id"])
    assert len(ent_side) == 1 and ent_side[0]["role"] == "buyer"


def test_unresolvable_empty_name():
    store, norm, resolver = fresh()
    t1 = make_tender(norm, {"tender_id": "U-1", "title": "Tender", "buyer": "***"})
    r = resolver.process_object(t1)
    assert r["mentions"][0]["status"] == "unresolvable"
    assert len(store._conn.execute(
        "SELECT DISTINCT obj_id FROM objects WHERE type='entity'").fetchall()) == 0
