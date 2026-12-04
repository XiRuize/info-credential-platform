"""B2 归一与口径 DoD 测试。

DoD：
- 同一 raw 重放幂等（同 obj 不重复建，重启后仍判重——索引从 Store 重建）；
- 多源交叉印证提升 confidence、升版本、每版本上链；
- 台账 4,895 行全量入库并标注口径（含重复与坏行，逐条有标注）。
"""

from __future__ import annotations

import hashlib
import json
import random

import pytest

from core.store import Store
from face_b.ingest import build_raw_envelope
from face_b.normalize import NormalizeService, confidence_grade, confidence_score

T0 = "2026-12-04T07:00:00Z"


def make_raw(source_id, tier, doc: dict, seq: int = 0) -> tuple[dict, bytes]:
    data = json.dumps(doc, ensure_ascii=False, sort_keys=True).encode("utf-8")
    raw = build_raw_envelope(
        source_id, tier, data,
        blob_ref="blob:sha256:" + hashlib.sha256(data).hexdigest(),
        now=T0,
    )
    return raw, data


def tender_doc(tid="T-1001", title="阿曼道路改造", country="OM", amount=12500.5,
               currency="OMR", status="open"):
    return {"tender_id": tid, "title": title, "country": country,
            "amount": amount, "currency": currency, "status": status}


@pytest.fixture()
def svc():
    store = Store()
    yield NormalizeService(store)
    store.close()


# ---------- 基础归一 ----------

def test_basic_normalization(svc):
    raw, data = make_raw("ADGPG-tender-portal", "api", tender_doc())
    r = svc.ingest_raw(raw, data)
    assert r["status"] == "ok"
    obj = svc.store.get_object(r["obj_id"])
    # 金额 → 整数最小单位（OMR 3 位小数）：12500.5 × 1000 = 12500500
    assert obj["payload"]["amount_minor"] == 12_500_500
    assert obj["koujing"] == {"kind": "active", "detail": "在招"}
    assert obj["confidence"] == "high"  # 官方源 0.85 + api 0 + 字段齐
    # 已上链
    entries = svc.store.chain_entries()
    assert any(e.payload_hash == obj["obj_hash"] for e in entries)


def test_missing_amount_not_zero_filled(svc):
    doc = tender_doc()
    del doc["amount"]
    raw, data = make_raw("ADGPG-tender-portal", "api", doc)
    r = svc.ingest_raw(raw, data)
    obj = svc.store.get_object(r["obj_id"])
    assert "amount_minor" not in obj["payload"]          # 缺失单列，不补零
    assert obj["confidence"] == "medium"                 # 缺金额 -0.10 → 0.75


def test_unknown_status_marks_other(svc):
    raw, data = make_raw("ADGPG-tender-portal", "api", tender_doc(status="weird"))
    r = svc.ingest_raw(raw, data)
    obj = svc.store.get_object(r["obj_id"])
    assert obj["koujing"]["kind"] == "other" and "待人工复核" in obj["koujing"]["detail"]


# ---------- DoD：重放幂等（含重启） ----------

def test_replay_idempotent(svc):
    raw, data = make_raw("ADGPG-tender-portal", "api", tender_doc())
    r1 = svc.ingest_raw(raw, data)
    r2 = svc.ingest_raw(raw, data)  # 同一 raw 重放
    assert r1["status"] == "ok" and r2["status"] == "duplicate"
    assert len(svc.store.chain_entries()) == 1       # 不重复上链


def test_replay_idempotent_after_restart(svc):
    raw, data = make_raw("ADGPG-tender-portal", "api", tender_doc())
    svc.ingest_raw(raw, data)
    # 模拟重启：新 service 实例挂同一 store，指纹索引从 Store 重建
    svc2 = NormalizeService(svc.store)
    r = svc2.ingest_raw(raw, data)
    assert r["status"] == "duplicate"


# ---------- DoD：多源交叉印证 ----------

def test_multi_source_merge_boosts_confidence(svc):
    r1 = svc.ingest_raw(*make_raw("WB-procnotices", "api", tender_doc()))
    obj1 = svc.store.get_object(r1["obj_id"])
    assert obj1["confidence"] == "medium"            # 0.75 单源

    # 不同源（不同 raw_id / content）同一业务身份 → merged
    doc2 = dict(tender_doc(), title="阿曼道路改造（镜像页）")
    r2 = svc.ingest_raw(*make_raw("ADGPG-tender-portal", "api", doc2))
    assert r2["status"] == "merged"
    assert r2["obj_id"] == r1["obj_id"]
    assert r2["version"] == 2
    assert r2["confidence"] == "high"                # 官方源 + 双源印证加分

    # 两版本各自上链，出处合并
    assert len(svc.store.chain_entries()) == 2
    prov = svc.store.get_provenance(r1["obj_id"])
    assert len(prov) == 2
    assert {p["source_id"] for p in prov} == {"WB-procnotices", "ADGPG-tender-portal"}


def test_proxy_tier_lower_confidence(svc):
    raw, data = make_raw("WB-procnotices", "proxy", tender_doc())
    r = svc.ingest_raw(raw, data)
    # 0.75 - 0.10(proxy) = 0.65 → medium；同源 api 是 0.75
    assert r["confidence"] == "medium"
    assert confidence_score("WB-procnotices", "proxy", {"title": "x", "amount_minor": 1}) < \
           confidence_score("WB-procnotices", "api", {"title": "x", "amount_minor": 1})


def test_browser_tier_high_confidence(svc):
    raw, data = make_raw("LoginWall-portal", "browser", tender_doc())
    r = svc.ingest_raw(raw, data)
    assert r["confidence"] == "high"                 # 人工在场 0.90 + 0.05


# ---------- 隔离区 ----------

def test_parse_failure_quarantined_blob_kept(svc):
    raw, data = make_raw("ADGPG-tender-portal", "api", {"a": 1})
    r = svc.ingest_raw(raw, data)                    # 顶层是 dict 但无任何归一字段
    # 无 title → 也能成对象（低置信度），不进隔离区
    assert r["status"] == "ok" and r["confidence"] == "low"
    # 真正的解析失败：坏 JSON
    bad = b"{not-json"
    raw_bad = build_raw_envelope("ADGPG-tender-portal", "api", bad,
                                 blob_ref="blob:sha256:" + hashlib.sha256(bad).hexdigest(), now=T0)
    r2 = svc.ingest_raw(raw_bad, bad)
    assert r2["status"] == "quarantined"
    assert len(svc.quarantine) == 1
    assert svc.store.get_blob(svc.quarantine[0]["blob_ref"]) == bad   # 原文保留


# ---------- DoD：台账 4,895 行全量入库并标注口径 ----------

def test_ledger_4895_rows_full_annotation(svc):
    rng = random.Random(20261204)
    items = []
    good_items = []                          # 只从好行抽重（坏行重放也该再进隔离区，但不混入计数）
    n_dup, n_bad = 0, 0
    for i in range(4895):
        roll = rng.random()
        if roll < 0.08 and good_items:       # ~8% 重复（重放已有好行）
            items.append(rng.choice(good_items))
            n_dup += 1
        elif roll < 0.10:                    # ~2% 坏行
            bad = b"corrupted-row-" + str(i).encode()
            raw = build_raw_envelope("ADGPG-tender-portal", "api", bad,
                                     blob_ref="blob:sha256:" + hashlib.sha256(bad).hexdigest(), now=T0)
            items.append((raw, bad))
            n_bad += 1
        else:                                # 正常行：部分缺金额
            doc = tender_doc(tid=f"T-{i:05d}", title=f"标的 {i}",
                             amount=None if roll < 0.25 else round(rng.uniform(1e3, 1e6), 2),
                             status=rng.choice(["open", "open", "closed", "preview"]))
            if doc["amount"] is None:
                del doc["amount"]
            items.append(make_raw("ADGPG-tender-portal", "api", doc))
            good_items.append(items[-1])

    summary = svc.ingest_batch(items)
    assert summary["total"] == 4895
    assert summary["annotated"] == 4895                     # 全量标注
    assert summary["quarantined"] == n_bad                  # 坏行全进隔离区
    assert summary["ok"] + summary["merged"] + summary["duplicate"] == 4895 - n_bad
    assert summary["duplicate"] >= n_dup                    # 重放行判重
    # 去重生效：对象数 = 新建数（ok+merged），且明显小于去重后的入库行数
    assert summary["objects"] == summary["ok"] + summary["merged"]
    assert summary["ok"] + summary["merged"] < 4895 - n_bad
    # 每条标注都有口径与置信度（口径标注完整）
    annotated = [r for r in svc._processed if r["status"] != "quarantined"]
    assert all("confidence" in r for r in annotated)
    for r in annotated:
        obj = svc.store.get_object(r["obj_id"])
        assert obj["confidence"] in {"high", "medium", "low"}
        assert obj["koujing"]["kind"] in {"active", "closed", "preview", "channel_verified", "other"}
    # 对象与链一致
    assert len(svc.store.chain_entries()) == summary["ok"] + summary["merged"]
