# -*- coding: utf-8 -*-
import unittest

from 数据分析模块.core.db import connect, init_db, insert
from 数据分析模块.core.evidence import EvidenceWriter, seal_dataset


class EvidenceTest(unittest.TestCase):
    def setUp(self):
        self.conn = connect(":memory:")
        init_db(self.conn)
        insert(self.conn, "datasets", {
            "dataset_id": "test_ds", "name": "test", "kind": "test", "path": "x",
            "rows": 0,
        })
        self.writer = EvidenceWriter(self.conn)

    def tearDown(self):
        self.conn.close()

    def test_chain_and_dataset_digest(self):
        e1 = self.writer.add("test_ds", source_file="x", sheet="s", row_no=1, raw={"a": 1}, excerpt="one")
        e2 = self.writer.add("test_ds", source_file="x", sheet="s", row_no=2, raw={"a": 2}, excerpt="two")
        seal_dataset(self.conn, self.writer, "test_ds", {"rows": 2})
        result = self.writer.verify_chain()
        self.assertTrue(result["ok"])
        self.assertEqual(result["datasets_checked"], 1)
        self.assertNotEqual(e1, e2)

    def test_tampering_evidence_is_detected(self):
        self.writer.add("test_ds", source_file="x", sheet="s", row_no=1, raw={"a": 1}, excerpt="one")
        seal_dataset(self.conn, self.writer, "test_ds", {"rows": 1})
        self.conn.execute("UPDATE evidence SET raw_json='{\"a\": 999}' WHERE dataset_id='test_ds'")
        self.conn.commit()
        result = self.writer.verify_chain()
        self.assertFalse(result["ok"])
        self.assertTrue(any("哈希不匹配" in p for p in result["problems"]))

    def test_tampering_audit_is_detected(self):
        self.writer.append_audit(actor="x", action="a", object_type="t", object_id="1", payload={"k": 1})
        self.conn.execute("UPDATE audit_events SET payload_json='{\"k\": 2}'")
        self.conn.commit()
        result = self.writer.verify_chain(verify_evidence=False)
        self.assertFalse(result["ok"])
        self.assertTrue(any("payload_hash" in p for p in result["problems"]))


if __name__ == "__main__":
    unittest.main()
