# -*- coding: utf-8 -*-
"""intake 扫描单测：manifest↔磁盘↔登记状态的四种判定。"""
from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from 数据获取模块.pipeline import intake

ROOT = Path(__file__).resolve().parents[1]
TMP = ROOT / "临时工作目录" / "_test_intake"


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def a_record(did: str, i: int, **over) -> dict:
    rec = {"record_id": f"R_{i}", "dataset_id": did, "source_url": "https://example.invalid/x",
           "captured_at": "2026-12-17T10:00:00+08:00", "as_of": "2026-12-17",
           "raw_ref": f"originals/x.json#row[{i}]", "raw_sha256": "a" * 64,
           "title": f"t{i}", "fields": {"date": "2026-01-01", "value": i}}
    rec.update(over)
    return rec


class IntakeScanTest(unittest.TestCase):
    def setUp(self):
        TMP.mkdir(parents=True, exist_ok=True)
        self.root = Path(tempfile.mkdtemp(prefix="intake_", dir=str(TMP)))
        self.d = self.root / "ds_demo"
        (self.d / "originals").mkdir(parents=True)
        self.addCleanup(shutil.rmtree, self.root, True)

    def _write(self, records, manifest, orig: bytes = b"{}"):
        (self.d / "originals" / "x.json").write_bytes(orig)
        with (self.d / "records.jsonl").open("w", encoding="utf-8") as f:
            for r in records:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        (self.d / "_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")

    def _a_manifest(self, rows: int, orig: bytes = b"{}") -> dict:
        osha = hashlib.sha256(orig).hexdigest()
        return {"dataset_id": "ds_demo", "rows": rows,
                "files": [{"path": "originals/x.json", "sha256": osha}],
                "dir_sha256": hashlib.sha256(osha.encode()).hexdigest()}

    def _scan(self, registered: dict) -> dict:
        with mock.patch.object(intake, "_registered", return_value=registered):
            rep = intake.scan(root=self.root)
        return rep["datasets"][0]

    def test_unregistered_when_not_in_06(self):
        self._write([a_record("ds_demo", 1)], self._a_manifest(1))
        r = self._scan({})
        self.assertEqual("unregistered", r["status"])
        self.assertEqual([], r["problems"])

    def test_integrated_when_sha_matches(self):
        self._write([a_record("ds_demo", 1)], self._a_manifest(1))
        reg = {"ds_demo": {"sha256": sha(self.d / "records.jsonl"), "rows": 1}}
        r = self._scan(reg)
        self.assertEqual("integrated", r["status"])
        self.assertEqual("A", r["format"])

    def test_changed_when_registered_sha_differs(self):
        self._write([a_record("ds_demo", 1)], self._a_manifest(1))
        reg = {"ds_demo": {"sha256": "0" * 64, "rows": 1}}
        self.assertEqual("changed", self._scan(reg)["status"])

    def test_manifest_rows_mismatch_is_invalid(self):
        self._write([a_record("ds_demo", 1)], self._a_manifest(99))
        r = self._scan({})
        self.assertEqual("invalid", r["status"])
        self.assertTrue(any("rows" in p for p in r["problems"]))

    def test_original_sha_mismatch_is_invalid(self):
        self._write([a_record("ds_demo", 1)], self._a_manifest(1, orig=b"{}"))
        (self.d / "originals" / "x.json").write_bytes(b"tampered")
        r = self._scan({})
        self.assertEqual("invalid", r["status"])
        self.assertTrue(any("sha256" in p for p in r["problems"]))

    def test_envelope_missing_field_is_invalid(self):
        bad = a_record("ds_demo", 1)
        bad.pop("raw_ref")
        self._write([bad], self._a_manifest(1))
        r = self._scan({})
        self.assertEqual("invalid", r["status"])
        self.assertTrue(any("raw_ref" in p for p in r["problems"]))

    def test_b_style_records_sha256(self):
        self._write([a_record("ds_demo", 1)], {})
        (self.d / "_manifest.json").write_text(json.dumps({
            "dataset_id": "ds_demo", "rows": 1, "records_sha256": "b" * 64}), encoding="utf-8")
        r = self._scan({})
        self.assertEqual("invalid", r["status"])
        self.assertTrue(any("records_sha256" in p for p in r["problems"]))


if __name__ == "__main__":
    unittest.main()