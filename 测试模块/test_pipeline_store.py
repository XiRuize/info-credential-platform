# -*- coding: utf-8 -*-
"""落盘仓库单测：幂等、按业务键替换、原文哈希、manifest 计数。"""
from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from 数据分析模块.core.normalize import sha256_text
from 数据获取模块.pipeline.spec import SourceSpec
from 数据获取模块.pipeline.store import DatasetStore, record_key

ROOT = Path(__file__).resolve().parents[1]
TEST_TMP = ROOT / "临时工作目录" / "_test_tmp"

SPEC = SourceSpec(
    source_id="f10_org", dataset_id="ds_test", name="测试数据集", publisher="unit-test",
    kind="company", grade="L3", access="api", integration_mode="api", confidence="中",
    endpoint="http://example.invalid", parser="f10_org", incremental_key="secucode",
)


class StoreTestBase(unittest.TestCase):
    def setUp(self):
        TEST_TMP.mkdir(parents=True, exist_ok=True)
        self.tmp = Path(tempfile.mkdtemp(prefix="pipeline_", dir=str(TEST_TMP)))
        self.store = DatasetStore("ds_test", root=self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


class AppendTest(StoreTestBase):
    def test_append_is_idempotent_and_bytes_stable(self):
        records = [{"secucode": "000001.SZ", "record": {"ORG_NAME": "平安银行"}},
                   {"secucode": "600000.SH", "record": {"ORG_NAME": "浦发银行"}}]
        first = self.store.append(records)
        self.assertEqual((2, 0, 2), (first.new, first.dup, first.rows))
        before = self.store.records.read_bytes()
        second = self.store.append(records)
        self.assertEqual((0, 2, 2), (second.new, second.dup, second.rows))
        self.assertEqual(before, self.store.records.read_bytes())

    def test_record_key_prefers_explicit_id(self):
        self.assertEqual("LEI_X", record_key({"record_id": "LEI_X", "a": 1}))
        self.assertEqual(record_key({"a": 1}), record_key({"a": 1}))
        self.assertEqual("RK_" + sha256_text('{"a":1}')[:16], record_key({"a": 1}))

    def test_rows_match_file_lines(self):
        self.store.append([{"i": i} for i in range(5)])
        lines = self.store.records.read_text(encoding="utf-8").strip().splitlines()
        self.assertEqual(5, len(lines))
        self.assertEqual(5, self.store.rows)


class UpsertTest(StoreTestBase):
    def test_meta_only_change_is_deduped_and_keeps_original_meta(self):
        old = {"secucode": "000001.SZ", "record": {"ORG_NAME": "A"},
               "meta": {"captured_at": "2026-12-01T00:00:00+08:00", "sha256": "1" * 64}}
        new = {"secucode": "000001.SZ", "record": {"ORG_NAME": "A"},
               "meta": {"captured_at": "2026-12-16T00:00:00+08:00", "sha256": "2" * 64}}
        self.store.upsert([old], key_field="secucode")
        res = self.store.upsert([new], key_field="secucode")
        self.assertEqual((0, 1, 1), (res.new, res.dup, res.rows))
        kept = json.loads(self.store.records.read_text(encoding="utf-8").strip())
        self.assertEqual("1" * 64, kept["meta"]["sha256"])

    def test_business_change_replaces_record(self):
        self.store.upsert([{"secucode": "000001.SZ", "record": {"ORG_NAME": "A"}}],
                          key_field="secucode")
        res = self.store.upsert([{"secucode": "000001.SZ", "record": {"ORG_NAME": "B"}}],
                                key_field="secucode")
        self.assertEqual((1, 0, 1), (res.new, res.dup, res.rows))
        kept = json.loads(self.store.records.read_text(encoding="utf-8").strip())
        self.assertEqual("B", kept["record"]["ORG_NAME"])

    def test_rewrite_is_byte_stable(self):
        records = [{"secucode": "1", "record": {"x": 1}}, {"secucode": "2", "record": {"x": 2}}]
        self.store.rewrite(records)
        first = self.store.records.read_bytes()
        self.store.rewrite(records)
        self.assertEqual(first, self.store.records.read_bytes())


class OriginalAndManifestTest(StoreTestBase):
    def test_save_original_writes_sha_line(self):
        info = self.store.save_original("2026-12-16/kw_p1.json", b'{"ok":true}')
        self.assertEqual(11, info["bytes"])
        self.store.flush_original_index()
        lines = (self.store.dir / "originals.sha256").read_text(encoding="utf-8").splitlines()
        self.assertEqual(1, len(lines))
        self.assertTrue(lines[0].endswith("originals/2026-12-16/kw_p1.json"))
        self.assertEqual(info["sha256"], lines[0].split()[0])

    def test_original_index_is_unique_and_sorted(self):
        """旧实现是追加写：同一路径抓 N 次就 N 行；现在按路径去重、排序落盘。"""
        for _ in range(3):
            self.store.save_original("2026-12-16/kw_p1.json", b'{"ok":true}')
        self.store.save_original("2026-12-16/kw_p2.json", b'{"ok":false}')
        index = self.store.flush_original_index().read_text(encoding="utf-8").splitlines()
        self.assertEqual(2, len(index))
        self.assertEqual(sorted(l.split("  ", 1)[1] for l in index),
                         [l.split("  ", 1)[1] for l in index])
        manifest = self.store.write_manifest(SPEC)
        self.assertEqual(2, manifest["originals"]["index_rows"])

    def test_manifest_records_rows_and_digest(self):
        self.store.append([{"secucode": "000001.SZ", "record": {}}])
        self.store.save_original("a.json", b"{}")
        manifest = self.store.write_manifest(SPEC, window={"since": "x", "until": "y"})
        self.assertEqual(1, manifest["rows"])
        self.assertEqual(1, manifest["originals"]["count"])
        self.assertEqual(64, len(manifest["records_sha256"]))
        on_disk = json.loads(self.store.manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(manifest["rows"], on_disk["rows"])
        self.assertEqual("y", on_disk["window"]["until"])

    def test_source_md_is_created_once(self):
        self.store.ensure_source_md(SPEC)
        path = self.store.source_md
        path.write_text("A 交付的说明", encoding="utf-8")
        self.store.ensure_source_md(SPEC)
        self.assertEqual("A 交付的说明", path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()