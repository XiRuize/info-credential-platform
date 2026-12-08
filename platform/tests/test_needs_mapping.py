"""B4 需求映射 DoD 测试。

DoD（README）：每条敞口都带 `is_estimate` 与依据文本。
口径 DoD（移植自老管线）：
- 板块规则 / 敞口系数逐字沿用 product/build_entities.py（题面原文一字不改）；
- 事实与估算严格分离：板块/金额是事实（L2 上链），强度/敞口是估算；
- 金额缺失不补零（单列计数）；多币种不折算（按币种分组，不发明汇率）；
- 保函只在 EPC/施工/装备类板块时前置置顶（运维类不硬塞）。
"""

from __future__ import annotations

import hashlib
import json

import pytest

from core.store import Store
from face_b.entity import EntityResolver
from face_b.ingest import build_raw_envelope
from face_b.needs import NeedsService, classify_sector, sector_rule
from face_b.normalize import NormalizeService

T0 = "2026-12-04T07:00:00Z"


def _ingest_tender(norm: NormalizeService, doc: dict,
                   source_id: str = "ADGPG-tender-portal", tier: str = "api") -> str:
    data = json.dumps(doc, ensure_ascii=False, sort_keys=True).encode("utf-8")
    raw = build_raw_envelope(
        source_id, tier, data,
        blob_ref="blob:sha256:" + hashlib.sha256(data).hexdigest(),
        now=T0,
    )
    rec = norm.ingest_raw(raw, data)
    assert rec["status"] in ("ok", "merged"), rec
    return rec["obj_id"]


def pipeline():
    store = Store(":memory:")
    norm = NormalizeService(store)
    resolver = EntityResolver(store)
    needs = NeedsService(store)
    return store, norm, resolver, needs


# ----------------------------------------------------------------------
# 1. 板块归类：确定性关键词，中英双语，特异板块优先
# ----------------------------------------------------------------------

@pytest.mark.parametrize("title,expected", [
    ("迪拜 900MW 光伏电站 EPC 总承包", "新能源EPC"),
    ("Offshore Platform Revamp Project", "海洋油气EPC"),
    ("海上平台油气田开发项目", "海洋油气EPC"),          # 特异板块优先于 油气化工
    ("炼化一体化装置施工总承包", "油气化工EPC"),
    ("330kV 变电站输电线路工程", "电力EPC"),
    ("Al Zahra Desalination Water Supply Phase 2", "水务EPC"),
    ("利雅得地铁 Rolling Stock 采购", "轨交装备"),
    ("跨海大桥引道公路施工", "交通基建"),
    ("钻井平台油服作业", "油服钻井"),
    ("高层住宅房建工程", "房建"),
    ("电厂长期运维 O&M 服务", "运维服务"),
    ("某货物采购（无可归类特征）", ""),                  # 未分类
])
def test_classify_sector(title, expected):
    assert classify_sector(title) == expected


# ----------------------------------------------------------------------
# 2. EPC 实体：保函前置置顶 + 强度加权 + 敞口算术 + is_estimate/basis（DoD）
# ----------------------------------------------------------------------

def test_epc_entity_guarantee_top_and_exposure_math():
    store, norm, resolver, needs = pipeline()
    t1 = _ingest_tender(norm, {"tender_id": "E-1", "title": "330kV 变电站 EPC 工程",
                               "country": "SA", "currency": "USD", "amount": "1000.00",
                               "buyer": "Power Grid Services Ltd"})
    r = resolver.process_object(t1)
    ent_id = r["mentions"][0]["entity_id"]

    out = needs.needs_for_entity(ent_id)
    assert out["sector_counts"] == {"电力EPC": 1} and out["amount_missing"] == 0
    # 保函前置置顶
    assert out["needs"][0]["line"] == "guarantee"
    # 强度 = 电力EPC 规则逐字移植
    rule = sector_rule("电力EPC")
    assert {n["line"]: n["strength"] for n in out["needs"]} == \
        {"guarantee": max(rule.values()), **rule}
    # 敞口算术：USD 1000.00 → 100000 minor；保函 8–15%、项目贷 30–55%
    g = out["needs"][0]["exposures"][0]
    assert g["currency"] == "USD"
    assert (g["est_low_minor"], g["est_high_minor"]) == (8000, 15000)
    mp = next(n for n in out["needs"] if n["line"] == "ma_project")
    assert (mp["exposures"][0]["est_low_minor"], mp["exposures"][0]["est_high_minor"]) == \
        (30000, 55000)
    # DoD：每条需求都带 is_estimate=True 与非空依据
    assert all(n["is_estimate"] is True and n["basis"] for n in out["needs"])


# ----------------------------------------------------------------------
# 3. 缺失金额不补零 + cash_mgmt 定性不折金额
# ----------------------------------------------------------------------

def test_missing_amount_not_zero_filled():
    store, norm, resolver, needs = pipeline()
    t1 = _ingest_tender(norm, {"tender_id": "M-1", "title": "风电场 EPC", "amount": "500.00",
                               "buyer": "Wind Power Builders Ltd"})
    t2 = _ingest_tender(norm, {"tender_id": "M-2", "title": "高压线路安装施工", "buyer": "Wind Power Builders Ltd"})  # 无金额
    resolver.process_object(t1)
    resolver.process_object(t2)
    ent_id = resolver.process_object(t2)["mentions"][0]["entity_id"]

    out = needs.needs_for_entity(ent_id)
    assert out["amount_missing"] == 1
    assert out["sector_counts"] == {"新能源EPC": 1, "安装施工": 1}
    # 敞口只由有金额的标的贡献（USD 500.00 → 50000 minor）
    mp = next(n for n in out["needs"] if n["line"] == "ma_project")
    assert mp["exposures"] == [{"currency": "USD", "est_low_minor": 15000, "est_high_minor": 27500}]
    # cash_mgmt：定性需求，敞口为空列表（不折金额）
    cm = next(n for n in out["needs"] if n["line"] == "cash_mgmt")
    assert cm["exposures"] == [] and "不折金额" in cm["basis"]


# ----------------------------------------------------------------------
# 4. 多币种不折算：按币种分组，不发明汇率
# ----------------------------------------------------------------------

def test_multicurrency_grouped_not_converted():
    store, norm, resolver, needs = pipeline()
    t1 = _ingest_tender(norm, {"tender_id": "F-1", "title": "海水淡化 EPC", "currency": "USD",
                               "amount": "1000.00", "buyer": "Gulf Water Contractors Ltd"})
    t2 = _ingest_tender(norm, {"tender_id": "F-2", "title": "净水厂扩建", "currency": "OMR",
                               "amount": "30.0", "buyer": "Gulf Water Contractors Ltd"})
    resolver.process_object(t1)
    r2 = resolver.process_object(t2)
    ent_id = r2["mentions"][0]["entity_id"]

    out = needs.needs_for_entity(ent_id)
    mp = next(n for n in out["needs"] if n["line"] == "ma_project")
    by_ccy = {e["currency"]: e for e in mp["exposures"]}
    # OMR 三位小数：30.0 OMR → 30000 baisa；USD 1000.00 → 100000 cents，互不折算
    assert by_ccy["USD"]["est_low_minor"] == 30000
    assert by_ccy["OMR"]["est_low_minor"] == 9000 and by_ccy["OMR"]["est_high_minor"] == 16500


# ----------------------------------------------------------------------
# 5. 运维类企业：保函不硬塞；强度排序确定性（同分按线名序）
# ----------------------------------------------------------------------

def test_om_entity_no_guarantee_and_stable_order():
    store, norm, resolver, needs = pipeline()
    t1 = _ingest_tender(norm, {"tender_id": "O-1", "title": "电站长期运维 O&M",
                               "buyer": "Steady Ops Maintenance Ltd"})
    r = resolver.process_object(t1)
    ent_id = r["mentions"][0]["entity_id"]
    out = needs.needs_for_entity(ent_id)
    lines = [n["line"] for n in out["needs"]]
    assert "guarantee" not in lines                        # 运维类不硬塞保函
    assert lines == ["cash_mgmt", "settlement", "fx", "ma_project", "trade_finance"]
    assert out["needs"][0]["strength"] == 3                # 运维以现金管理为结构性刚需


# ----------------------------------------------------------------------
# 6. 未分类板块走兜底规则，且未分类计数单列
# ----------------------------------------------------------------------

def test_unclassified_sector_default_rule():
    store, norm, resolver, needs = pipeline()
    t1 = _ingest_tender(norm, {"tender_id": "U-1", "title": "办公家具采购一批",
                               "buyer": "General Trading House Ltd"})
    r = resolver.process_object(t1)
    ent_id = r["mentions"][0]["entity_id"]
    out = needs.needs_for_entity(ent_id)
    assert out["unclassified"] == 1
    assert out["sector_counts"] == {}
    # 兜底：settlement 2 / fx 1 / cash_mgmt 1，不出现结构性刚需线
    assert {n["line"]: n["strength"] for n in out["needs"]} == \
        {"settlement": 2, "fx": 1, "cash_mgmt": 1}


# ----------------------------------------------------------------------
# 7. 集成：多标的 × 多实体 × 别名归并 → 强度按实体聚合，证据链可回溯
# ----------------------------------------------------------------------

def test_integration_multi_sector_multi_entity():
    store, norm, resolver, needs = pipeline()
    # 实体 A：两单 EPC（电力 + 新能源）→ 强度求和；按固定顺序处理，canonical_name 确定
    t1 = _ingest_tender(norm, {"tender_id": "I-1", "title": "变电站 EPC", "amount": "100.00",
                               "buyer": "China Power Builders Ltd"})
    t2 = _ingest_tender(norm, {"tender_id": "I-2", "title": "光伏电站总承包", "amount": "200.00",
                               "buyer": "CHINA POWER BUILDERS LTD"})
    t3 = _ingest_tender(norm, {"tender_id": "I-3", "title": "港口机械维保", "buyer": "Harbor Ops Ltd"})
    for tid in (t1, t2, t3):
        resolver.process_object(tid)

    ents = store._conn.execute(
        "SELECT DISTINCT obj_id FROM objects WHERE type='entity'").fetchall()
    assert len(ents) == 2
    by_name = {needs.needs_for_entity(e[0])["canonical_name"]: e[0] for e in ents}
    out_a = needs.needs_for_entity(by_name["China Power Builders Ltd"])
    # 电力(3) + 新能源(3) → ma_project/trade_finance/fx/settlement 强度 6
    mp = next(n for n in out_a["needs"] if n["line"] == "ma_project")
    assert mp["strength"] == 6
    # 两单金额同币种 USD 相加：300.00 → 30000 minor；保函 8–15% → 2400–4500
    g = out_a["needs"][0]
    assert g["line"] == "guarantee"
    assert g["exposures"] == [{"currency": "USD", "est_low_minor": 2400, "est_high_minor": 4500}]
    assert out_a["amount_missing"] == 0
    # 实体 B：无 guarantee，且证据链指向自己的标的
    out_b = needs.needs_for_entity(by_name["Harbor Ops Ltd"])
    assert all(n["line"] != "guarantee" for n in out_b["needs"])
    assert len(out_b["tenders"]) == 1 and out_b["tenders"][0]["obj_id"] is not None
