"""C4 DoD 测试：三分区语义 + 决策与证据同事务（故障注入不出现"有日志无记录"）+ 截断检测。"""

import hashlib
import json
import os
import sqlite3

import pytest

from core.store import Store
from core.chain import HashChain, LocalHmacAnchor
from core.chain.merkle import mth
from core.normalize import jcs, ulid

ANCHOR_KEY = b"c4-test-anchor-key"


# ---------------------------------------------------------------------------
# Blob 区：内容寻址、只增不改
# ---------------------------------------------------------------------------

def test_blob_content_addressed_idempotent():
    s = Store()
    ref1 = s.put_blob(b"original html")
    ref2 = s.put_blob(b"original html")
    assert ref1 == ref2 and s.stats()["blobs"] == 1
    assert s.get_blob(ref1) == b"original html"
    s.close()


def test_blob_same_hash_different_content_rejected():
    s = Store()
    ref = s.put_blob(b"payload A")
    digest = ref.removeprefix("blob:sha256:")
    # PRIMARY KEY 兜底：同哈希重复插入直接被数据库拒绝
    with pytest.raises(sqlite3.IntegrityError):
        with s._lock, s._tx():
            s._conn.execute(
                "INSERT INTO blobs (content_hash, data, size, created_at) VALUES (?, ?, ?, ?)",
                (digest, b"payload B", 9, "2026-12-04T00:00:00Z"),
            )
    assert s.get_blob(ref) == b"payload A"
    s.close()


def test_blob_tamper_detected_by_audit():
    s = Store()
    ref = s.put_blob(b"evidence bytes")
    # 直接改库（模拟攻击者拿到盘）→ 完整性审计必须抓出来
    s._conn.execute("UPDATE blobs SET data = ? WHERE 1=1", (b"tampered!",))
    report = s.verify_integrity(ANCHOR_KEY)
    assert report["blobs_ok"] is False
    assert any("blob" in p for p in report["problems"])
    s.close()


# ---------------------------------------------------------------------------
# 对象区：版本化，obj_hash 覆盖业务内容
# ---------------------------------------------------------------------------

def test_object_versioning_and_latest():
    s = Store()
    p = {"name": "Oman road", "amount_minor": 1000}
    r1 = s.put_object(obj_id="OBJ-1", obj_type="tender", payload=p, confidence="high")
    p2 = {**p, "amount_minor": 2000}
    r2 = s.put_object(obj_id="OBJ-1", obj_type="tender", payload=p2, confidence="high")
    assert r2["version"] == r1["version"] + 1
    latest = s.get_object("OBJ-1")
    assert latest["version"] == r2["version"]
    assert latest["payload"]["amount_minor"] == 2000
    v1 = s.get_object("OBJ-1", version=r1["version"])
    assert v1["payload"]["amount_minor"] == 1000
    s.close()


def test_object_hash_stable_under_id_change():
    """obj_hash 不含 obj_id/版本：同内容不同 ID 的对象哈希一致（内容寻址语义）。"""
    s = Store()
    payload = {"koujing": {"kind": "active"}, "confidence": "high", "type": "tender", "payload": {"n": 1}}
    h1 = s.put_object(obj_id="A", obj_type="tender", payload={"n": 1}, confidence="high", koujing={"kind": "active"})
    h2 = s.put_object(obj_id="B", obj_type="tender", payload={"n": 1}, confidence="high", koujing={"kind": "active"})
    assert h1["obj_hash"] == h2["obj_hash"]
    s.close()


def test_object_content_change_changes_hash():
    s = Store()
    a = s.put_object(obj_id="A", obj_type="tender", payload={"n": 1}, confidence="high")
    b = s.put_object(obj_id="A", obj_type="tender", payload={"n": 2}, confidence="high")
    assert a["obj_hash"] != b["obj_hash"]
    s.close()


# ---------------------------------------------------------------------------
# 链区：只追加、seq 连续、与 C3 验证打通
# ---------------------------------------------------------------------------

def test_chain_append_and_verify_via_c3():
    s = Store()
    for i in range(10):
        s.append_chain("sha256:" + hashlib.sha256(f"cred-{i}".encode()).hexdigest())
    entries = s.chain_entries()
    ok, break_at = HashChain.verify(entries)
    assert ok and break_at is None
    assert [e.seq for e in entries] == list(range(10))
    s.close()


# ---------------------------------------------------------------------------
# 决策与证据同事务（DoD：故障注入后不出现"有日志无记录"）
# ---------------------------------------------------------------------------

def test_commit_decision_ok_all_three_present():
    s = Store()
    r = s.commit_decision({"action": "pay", "amount_minor": 1250000}, b"evidence snapshot")
    d = s.get_decision(r["decision_id"])
    assert s.get_blob(d["blob_ref"]) == b"evidence snapshot"
    st = s.stats()
    assert st["decisions"] == 1 and st["blobs"] == 1
    s.close()


def test_fault_injection_no_log_without_record():
    """DoD 核心用例：证据落库后、决策记录写入前抛异常 → 全回滚。

    审计日志与业务记录在同一事务内，任何一方都不该幸存。
    """
    s = Store()
    before = s.stats()
    with pytest.raises(RuntimeError, match="injected"):
        s.commit_decision(
            {"action": "pay", "amount_minor": 1},
            b"evidence that must vanish",
            _fault_hook=lambda: (_ for _ in ()).throw(RuntimeError("injected fault")),
        )
    after = s.stats()
    assert after == before, f"事务未回滚干净: {before} -> {after}"
    # 审计日志里也不能有这次提交的痕迹
    logs = s._conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
    assert logs == 0
    s.close()


def test_decision_tamper_payload_detectable():
    s = Store()
    r = s.commit_decision({"action": "pay", "amount_minor": 100}, b"ev")
    d = s.get_decision(r["decision_id"])
    assert d["payload_hash"] == jcs.sha256_of_canonical({"action": "pay", "amount_minor": 100})
    assert d["payload_hash"] != jcs.sha256_of_canonical({"action": "pay", "amount_minor": 101})
    s.close()


# ---------------------------------------------------------------------------
# 每日锚点 + 截断检测（与 C3 联动）
# ---------------------------------------------------------------------------

def _seed_chain(s: Store, n=12):
    for i in range(n):
        s.append_chain("sha256:" + hashlib.sha256(f"obj-{i}".encode()).hexdigest())


def test_seal_day_and_integrity_ok():
    s = Store()
    _seed_chain(s)
    record = s.seal_day(LocalHmacAnchor(ANCHOR_KEY), date="2026-12-04")
    assert record["tree_size"] == 12
    report = s.verify_integrity(ANCHOR_KEY)
    assert report == {"blobs_ok": True, "chain_ok": True, "anchor_ok": True, "problems": []}
    s.close()


def test_truncation_detected_by_anchor():
    """截断链尾（直接删最后一条，模拟攻击者拿到库）→ 完整性审计失败。"""
    s = Store()
    _seed_chain(s, n=12)
    s.seal_day(LocalHmacAnchor(ANCHOR_KEY), date="2026-12-04")
    s._conn.execute("DELETE FROM chain_entries WHERE seq >= 10")
    report = s.verify_integrity(ANCHOR_KEY)
    assert report["anchor_ok"] is False
    assert any("truncation" in p or "不符" in p for p in report["problems"])
    s.close()


def test_anchor_record_tamper_detected():
    s = Store()
    _seed_chain(s)
    s.seal_day(LocalHmacAnchor(ANCHOR_KEY), date="2026-12-04")
    s._conn.execute("UPDATE anchors SET root = ?", ("sha256:" + "ee" * 32,))
    report = s.verify_integrity(ANCHOR_KEY)
    assert report["anchor_ok"] is False
    s.close()


# ---------------------------------------------------------------------------
# 文件库：持久化与重开
# ---------------------------------------------------------------------------

def test_persist_and_reopen(tmp_path):
    db = tmp_path / "store.db"
    s1 = Store(db)
    s1.put_blob(b"doc")
    s1.append_chain("sha256:" + "ab" * 32)
    s1.close()

    s2 = Store(db)
    assert s2.stats()["blobs"] == 1
    assert len(s2.chain_entries()) == 1
    assert s2.chain_entries()[0].prev_hash == "genesis"
    s2.close()


def test_single_write_entry_discipline():
    """唯一写入口的文档性测试：写路径集中在 Store 方法，链区 seq 由存储层管理。"""
    s = Store()
    s.append_chain("sha256:" + "11" * 32)
    # 外部无法绕过 seq 管理：直接插一条 seq=999 的脏行会被 verify 抓出
    s._conn.execute(
        "INSERT INTO chain_entries (seq, prev_hash, payload_hash, entry_hash, created_at)"
        " VALUES (999, 'genesis', 'sha256:" + "22" * 32 + "', 'sha256:" + "33" * 32 + "', '2026-12-04T00:00:00Z')"
    )
    ok, break_at = HashChain.verify(s.chain_entries())
    assert not ok and break_at == 1
    s.close()
