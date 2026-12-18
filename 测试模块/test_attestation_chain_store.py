# -*- coding: utf-8 -*-
"""C3/C4 测试：哈希链、Merkle、锚点、三分区 Store 与事务回滚。"""

import dataclasses
import hashlib
import sqlite3
import tempfile
import unittest
from pathlib import Path

from 数据存储模块.attestation import Store, LocalHmacAnchor, verify_with_anchor
from 数据存储模块.attestation.chain import HashChain
from 数据存储模块.attestation.chain.chain import compute_entry_hash
from 数据存储模块.attestation.chain.merkle import inclusion_proof, mth, verify_inclusion
from 数据存储模块.attestation.chain.anchors import verify_anchor_record
from 数据存储模块.attestation.normalize import jcs

ANCHOR_KEY = b"c4-test-anchor-key"


def _build_chain(n=50):
    chain = HashChain()
    for i in range(n):
        chain.append("sha256:" + hashlib.sha256(f"cred-{i}".encode()).hexdigest())
    return chain


class TestChain(unittest.TestCase):
    def test_chain_valid_after_append(self):
        ok, break_at = HashChain.verify(_build_chain().entries)
        self.assertTrue(ok)
        self.assertIsNone(break_at)

    def test_chain_empty(self):
        ok, _ = HashChain.verify([])
        self.assertTrue(ok)

    def test_tampered_payload_hash_detected(self):
        entries = _build_chain().entries
        tampered = [
            dataclasses.replace(e, payload_hash="sha256:" + "f" * 64) if i == 10 else e
            for i, e in enumerate(entries)
        ]
        ok, break_at = HashChain.verify(tampered)
        self.assertFalse(ok)
        self.assertEqual(break_at, 10)

    def test_tampered_with_recomputed_entry_hash_still_caught_by_next_link(self):
        entries = _build_chain().entries
        e10 = entries[10]
        forged = dataclasses.replace(
            e10,
            payload_hash="sha256:" + "a" * 64,
            entry_hash=compute_entry_hash(e10.seq, e10.prev_hash, "sha256:" + "a" * 64),
        )
        tampered = [forged if i == 10 else e for i, e in enumerate(entries)]
        ok, break_at = HashChain.verify(tampered)
        self.assertFalse(ok)
        self.assertEqual(break_at, 11)

    def test_seq_gap_detected(self):
        entries = _build_chain(5).entries
        gapped = [e for i, e in enumerate(entries) if i != 2]
        ok, break_at = HashChain.verify(gapped)
        self.assertFalse(ok)
        self.assertEqual(break_at, 2)


class TestMerkle(unittest.TestCase):
    def test_merkle_inclusion_all_indices(self):
        for n in (1, 2, 3, 4, 5, 7, 8, 13, 16):
            leaves = [hashlib.sha256(f"leaf-{i}".encode()).digest() for i in range(n)]
            root = mth(leaves)
            for i in range(n):
                with self.subTest(n=n, index=i):
                    proof = inclusion_proof(leaves, i)
                    self.assertTrue(verify_inclusion(leaves[i], i, n, proof, root))

    def test_merkle_tampered_leaf_rejected(self):
        leaves = [hashlib.sha256(f"leaf-{i}".encode()).digest() for i in range(7)]
        root = mth(leaves)
        evil = hashlib.sha256(b"evil").digest()
        self.assertFalse(verify_inclusion(evil, 3, 7, inclusion_proof(leaves, 3), root))

    def test_merkle_wrong_index_and_size_rejected(self):
        leaves = [hashlib.sha256(f"leaf-{i}".encode()).digest() for i in range(7)]
        root = mth(leaves)
        self.assertFalse(verify_inclusion(leaves[2], 4, 7, inclusion_proof(leaves, 2), root))
        leaves6 = leaves[:5] + [hashlib.sha256(b"extra").digest()]
        root6 = mth(leaves6)
        self.assertFalse(verify_inclusion(leaves6[5], 5, 5, inclusion_proof(leaves6, 5), root6))

    def test_mth_empty_and_single(self):
        self.assertEqual(mth([]), hashlib.sha256(b"").digest())
        leaf = hashlib.sha256(b"x").digest()
        self.assertEqual(mth([leaf]), hashlib.sha256(b"\x00" + leaf).digest())


class TestAnchor(unittest.TestCase):
    def test_anchor_seal_verify_and_tamper(self):
        anchor = LocalHmacAnchor(ANCHOR_KEY)
        record = anchor.seal(root="sha256:" + "11" * 32, tree_size=42, date="2026-12-04")
        self.assertTrue(verify_anchor_record(record, ANCHOR_KEY))
        record["root"] = "sha256:" + "ee" * 32
        self.assertFalse(verify_anchor_record(record, ANCHOR_KEY))

    def test_anchor_wrong_key_rejected(self):
        record = LocalHmacAnchor(ANCHOR_KEY).seal(root="sha256:" + "11" * 32, tree_size=42)
        self.assertFalse(verify_anchor_record(record, b"other-key"))

    def test_full_verify_ok_and_truncation_detected(self):
        entries = _build_chain(30).entries
        leaves = HashChain.leaf_hashes(entries)
        root = "sha256:" + mth(leaves).hex()
        record = LocalHmacAnchor(ANCHOR_KEY).seal(root=root, tree_size=len(entries))
        ok, reason = verify_with_anchor(entries, record)
        self.assertTrue(ok, reason)
        ok, reason = verify_with_anchor(entries[:25], record)
        self.assertFalse(ok)
        self.assertIn("truncation", reason)

    def test_tampered_entry_detected_by_chain_check(self):
        chain = _build_chain(30)
        entries = list(chain.entries)
        entries[7] = dataclasses.replace(entries[7], payload_hash="sha256:" + "c" * 64)
        leaves = HashChain.leaf_hashes(chain.entries)
        record = LocalHmacAnchor(ANCHOR_KEY).seal(root="sha256:" + mth(leaves).hex(), tree_size=30)
        ok, reason = verify_with_anchor(entries, record)
        self.assertFalse(ok)
        self.assertIn("chain broken", reason)


class TestStore(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")

    def tearDown(self):
        self.store.close()

    def test_blob_content_addressed_idempotent(self):
        ref1 = self.store.put_blob(b"original html")
        ref2 = self.store.put_blob(b"original html")
        self.assertEqual(ref1, ref2)
        self.assertEqual(self.store.stats()["blobs"], 1)
        self.assertEqual(self.store.get_blob(ref1), b"original html")

    def test_blob_same_hash_different_content_rejected(self):
        ref = self.store.put_blob(b"payload A")
        digest = ref.removeprefix("blob:sha256:")
        with self.assertRaises(sqlite3.IntegrityError):
            with self.store._lock, self.store._tx():
                self.store._conn.execute(
                    "INSERT INTO blobs (content_hash, data, size, created_at) VALUES (?, ?, ?, ?)",
                    (digest, b"payload B", 9, "2026-12-04T00:00:00Z"),
                )
        self.assertEqual(self.store.get_blob(ref), b"payload A")

    def test_blob_tamper_detected_by_audit(self):
        self.store.put_blob(b"evidence bytes")
        self.store._conn.execute("UPDATE blobs SET data = ? WHERE 1=1", (b"tampered!",))
        report = self.store.verify_integrity(ANCHOR_KEY)
        self.assertFalse(report["blobs_ok"])
        self.assertTrue(any("blob" in p for p in report["problems"]))

    def test_object_versioning_and_latest(self):
        p = {"name": "Oman road", "amount_minor": 1000}
        r1 = self.store.put_object(obj_id="OBJ-1", obj_type="tender", payload=p, confidence="high")
        p2 = {**p, "amount_minor": 2000}
        r2 = self.store.put_object(obj_id="OBJ-1", obj_type="tender", payload=p2, confidence="high")
        self.assertEqual(r2["version"], r1["version"] + 1)
        latest = self.store.get_object("OBJ-1")
        self.assertEqual(latest["payload"]["amount_minor"], 2000)
        v1 = self.store.get_object("OBJ-1", version=r1["version"])
        self.assertEqual(v1["payload"]["amount_minor"], 1000)

    def test_object_hash_stable_under_id_change(self):
        h1 = self.store.put_object(obj_id="A", obj_type="tender", payload={"n": 1}, confidence="high", koujing={"kind": "active"})
        h2 = self.store.put_object(obj_id="B", obj_type="tender", payload={"n": 1}, confidence="high", koujing={"kind": "active"})
        self.assertEqual(h1["obj_hash"], h2["obj_hash"])

    def test_object_content_change_changes_hash(self):
        a = self.store.put_object(obj_id="A", obj_type="tender", payload={"n": 1}, confidence="high")
        b = self.store.put_object(obj_id="A", obj_type="tender", payload={"n": 2}, confidence="high")
        self.assertNotEqual(a["obj_hash"], b["obj_hash"])

    def test_chain_append_and_verify_via_c3(self):
        for i in range(10):
            self.store.append_chain("sha256:" + hashlib.sha256(f"cred-{i}".encode()).hexdigest())
        entries = self.store.chain_entries()
        ok, break_at = HashChain.verify(entries)
        self.assertTrue(ok)
        self.assertIsNone(break_at)
        self.assertEqual([e.seq for e in entries], list(range(10)))

    def test_commit_decision_and_tamper(self):
        r = self.store.commit_decision({"action": "pay", "amount_minor": 1250000}, b"evidence snapshot")
        d = self.store.get_decision(r["decision_id"])
        self.assertEqual(self.store.get_blob(d["blob_ref"]), b"evidence snapshot")
        self.assertEqual(d["payload_hash"], jcs.sha256_of_canonical({"action": "pay", "amount_minor": 1250000}))
        self.assertNotEqual(d["payload_hash"], jcs.sha256_of_canonical({"action": "pay", "amount_minor": 1250001}))

    def test_fault_injection_no_log_without_record(self):
        before = self.store.stats()
        with self.assertRaisesRegex(RuntimeError, "injected"):
            self.store.commit_decision(
                {"action": "pay", "amount_minor": 1},
                b"evidence that must vanish",
                _fault_hook=lambda: (_ for _ in ()).throw(RuntimeError("injected fault")),
            )
        self.assertEqual(self.store.stats(), before)
        logs = self.store._conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
        self.assertEqual(logs, 0)

    def test_seal_day_integrity_ok_and_tamper_detected(self):
        for i in range(12):
            self.store.append_chain("sha256:" + hashlib.sha256(f"obj-{i}".encode()).hexdigest())
        record = self.store.seal_day(LocalHmacAnchor(ANCHOR_KEY), date="2026-12-04")
        self.assertEqual(record["tree_size"], 12)
        self.assertEqual(
            self.store.verify_integrity(ANCHOR_KEY),
            {"blobs_ok": True, "chain_ok": True, "anchor_ok": True, "problems": []},
        )

    def test_truncation_and_anchor_tamper_detected(self):
        for i in range(12):
            self.store.append_chain("sha256:" + hashlib.sha256(f"obj-{i}".encode()).hexdigest())
        self.store.seal_day(LocalHmacAnchor(ANCHOR_KEY), date="2026-12-04")
        self.store._conn.execute("DELETE FROM chain_entries WHERE seq >= 10")
        report = self.store.verify_integrity(ANCHOR_KEY)
        self.assertFalse(report["anchor_ok"])
        self.assertTrue(any("truncation" in p or "不符" in p for p in report["problems"]))

    def test_anchor_record_tamper_detected(self):
        for i in range(12):
            self.store.append_chain("sha256:" + hashlib.sha256(f"obj-{i}".encode()).hexdigest())
        self.store.seal_day(LocalHmacAnchor(ANCHOR_KEY), date="2026-12-04")
        self.store._conn.execute("UPDATE anchors SET root = ?", ("sha256:" + "ee" * 32,))
        self.assertFalse(self.store.verify_integrity(ANCHOR_KEY)["anchor_ok"])

    def test_single_write_entry_discipline(self):
        self.store.append_chain("sha256:" + "11" * 32)
        self.store._conn.execute(
            "INSERT INTO chain_entries (seq, prev_hash, payload_hash, entry_hash, created_at)"
            " VALUES (999, 'genesis', 'sha256:" + "22" * 32 + "', 'sha256:" + "33" * 32 + "', '2026-12-04T00:00:00Z')"
        )
        ok, break_at = HashChain.verify(self.store.chain_entries())
        self.assertFalse(ok)
        self.assertEqual(break_at, 1)

    def test_persist_and_reopen(self):
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "store.db"
            s1 = Store(db)
            s1.put_blob(b"doc")
            s1.append_chain("sha256:" + "ab" * 32)
            s1.close()
            s2 = Store(db)
            try:
                self.assertEqual(s2.stats()["blobs"], 1)
                self.assertEqual(len(s2.chain_entries()), 1)
                self.assertEqual(s2.chain_entries()[0].prev_hash, "genesis")
            finally:
                s2.close()


if __name__ == "__main__":
    unittest.main()