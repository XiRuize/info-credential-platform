# -*- coding: utf-8 -*-
"""C5/C6 测试：离线证据包、逐项篡改拒验、角色披露与零交叉泄漏。"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from 数据存储模块.attestation import Store, LocalHmacAnchor
from 数据存储模块.attestation.normalize import jcs
from 数据分析模块.verification import (
    ROLES,
    build_evidence_package,
    export_role_package,
    verify_evidence_package,
    verify_role_package,
)
from 数据分析模块.verification.disclosure import visible_paths

ROOT = Path(__file__).resolve().parents[1]
ANCHOR_KEY = bytes.fromhex("c0ffee" + "00" * 29)
ANCHOR_KEY_HEX = ANCHOR_KEY.hex()
DISCLOSURE_KEY = bytes.fromhex("deadbeef" + "11" * 28)

PAYLOAD = {
    "title": "阿曼道路招标-T-2026-0417",
    "country": "OM",
    "amount_minor": 12_500_000,
    "currency": "OMR",
    "bidder_share": 0.35,
    "internal_note": "机密-竞争对手报价评估记录X7Q",
}


def _seed_store():
    s = Store(":memory:")
    obj = s.put_object(
        obj_id="OBJ-DISC-1", obj_type="tender", payload=dict(PAYLOAD),
        confidence="high", koujing={"kind": "active"},
    )
    s.append_chain(obj["obj_hash"])
    for i in range(5):
        s.append_chain("sha256:" + hashlib.sha256(f"other-{i}".encode()).hexdigest())
    s.seal_day(LocalHmacAnchor(ANCHOR_KEY), date="2026-12-04")
    return s


class TestEvidencePackage(unittest.TestCase):
    def setUp(self):
        self.store = _seed_store()
        self.pkg = build_evidence_package(self.store, "OBJ-DISC-1")

    def tearDown(self):
        self.store.close()

    def test_end_to_end_pass(self):
        result = verify_evidence_package(self.pkg, ANCHOR_KEY)
        self.assertEqual(result["status"], "pass", result)
        self.assertEqual(
            [c["check"] for c in result["checks"]],
            [
                "package_format", "subject_hash", "chain_segment", "subject_on_chain",
                "inclusion_proof", "root_consistency", "tree_size_consistency", "anchor_commitment",
            ],
        )
        self.assertTrue(all(c["ok"] for c in result["checks"]))

    def test_package_carries_all_material(self):
        self.assertEqual(self.pkg["subject"]["payload"]["amount_minor"], 12_500_000)
        self.assertTrue(self.pkg["anchor"]["mac"])
        self.assertTrue(self.pkg["chain_segment"]["inclusion_proof"])

    def test_offline_cli(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "pkg.json"
            path.write_text(json.dumps(self.pkg, ensure_ascii=False), encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, "-m", "数据分析模块.verification.cli", "verify", str(path), "--anchor-key", ANCHOR_KEY_HEX],
                capture_output=True, text=True, cwd=ROOT, timeout=60,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("PASS", proc.stdout)

    def test_js_verifier_agrees_with_python(self):
        if shutil.which("node") is None:
            self.skipTest("node 不可用")
        with tempfile.TemporaryDirectory() as td:
            fixture = Path(td) / "fixture.json"
            fixture.write_text(json.dumps(self.pkg, ensure_ascii=False), encoding="utf-8")
            env = {**os.environ, "EVIDENCE_FIXTURE": str(fixture), "ANCHOR_KEY_HEX": ANCHOR_KEY_HEX}
            proc = subprocess.run(
                ["node", "--test", "verify.test.js"],
                capture_output=True, text=True, cwd=ROOT / "数据分析模块" / "verification" / "web",
                env=env, timeout=60,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def _failed(self, result):
        return {c["check"] for c in result["checks"] if not c["ok"]}

    def test_tamper_payload(self):
        self.pkg["subject"]["payload"]["amount_minor"] += 1
        r = verify_evidence_package(self.pkg, ANCHOR_KEY)
        self.assertEqual(r["status"], "fail")
        self.assertIn("subject_hash", self._failed(r))

    def test_tamper_chain_entry(self):
        self.pkg["chain_segment"]["entries"][2]["payload_hash"] = "sha256:" + "ff" * 32
        r = verify_evidence_package(self.pkg, ANCHOR_KEY)
        self.assertEqual(r["status"], "fail")
        self.assertIn("chain_segment", self._failed(r))

    def test_tamper_recomputed_entry_hash_attacker(self):
        e = self.pkg["chain_segment"]["entries"][2]
        e["payload_hash"] = "sha256:" + "ee" * 32
        e["entry_hash"] = jcs.sha256_of_canonical({
            "seq": e["seq"], "prev_hash": e["prev_hash"], "payload_hash": e["payload_hash"],
        })
        r = verify_evidence_package(self.pkg, ANCHOR_KEY)
        self.assertEqual(r["status"], "fail")
        self.assertIn("chain_segment", self._failed(r))

    def test_swap_leaf_index(self):
        other = next(e for e in self.pkg["chain_segment"]["entries"] if e["payload_hash"] != self.pkg["subject"]["obj_hash"])
        self.pkg["chain_segment"]["leaf_index"] = other["seq"]
        r = verify_evidence_package(self.pkg, ANCHOR_KEY)
        self.assertEqual(r["status"], "fail")
        self.assertIn("subject_on_chain", self._failed(r))

    def test_break_inclusion_proof(self):
        self.pkg["chain_segment"]["inclusion_proof"][0] = "00" * 32
        r = verify_evidence_package(self.pkg, ANCHOR_KEY)
        self.assertEqual(r["status"], "fail")
        self.assertIn("inclusion_proof", self._failed(r))

    def test_mismatch_root(self):
        self.pkg["chain_segment"]["root"] = "sha256:" + "dd" * 32
        r = verify_evidence_package(self.pkg, ANCHOR_KEY)
        self.assertEqual(r["status"], "fail")
        self.assertTrue({"inclusion_proof", "root_consistency"} & self._failed(r))

    def test_truncate_chain_in_package(self):
        self.pkg["chain_segment"]["entries"] = self.pkg["chain_segment"]["entries"][:-2]
        self.pkg["chain_segment"]["tree_size"] -= 2
        r = verify_evidence_package(self.pkg, ANCHOR_KEY)
        self.assertEqual(r["status"], "fail")
        self.assertIn("tree_size_consistency", self._failed(r))

    def test_wrong_anchor_key(self):
        r = verify_evidence_package(self.pkg, bytes.fromhex("ff" * 32))
        self.assertEqual(r["status"], "fail")
        self.assertIn("anchor_commitment", self._failed(r))

    def test_tamper_anchor_root(self):
        self.pkg["anchor"]["root"] = "sha256:" + "cc" * 32
        r = verify_evidence_package(self.pkg, ANCHOR_KEY)
        self.assertEqual(r["status"], "fail")
        self.assertIn("root_consistency", self._failed(r))


class TestDisclosure(unittest.TestCase):
    def setUp(self):
        self.store = _seed_store()

    def tearDown(self):
        self.store.close()

    def _export_all(self):
        return {role: export_role_package(self.store, "OBJ-DISC-1", role, DISCLOSURE_KEY) for role in ROLES}

    def test_role_visibility_ladder(self):
        got = {role: set(visible_paths(role, {"payload": dict(PAYLOAD)})) for role in ROLES}
        self.assertEqual(got["regulator"], {f"payload.{k}" for k in PAYLOAD})
        self.assertIn("payload.bidder_share", got["buyer"])
        self.assertIn("payload.amount_minor", got["buyer"])
        self.assertEqual(
            got["competitor"],
            {"payload.title", "payload.country", "payload.currency", "payload.amount_minor"},
        )
        self.assertEqual(got["public"], {"payload.country"})
        self.assertTrue(got["regulator"] >= got["buyer"] > got["competitor"] > got["public"])

    def test_threshold_below_hides_amount(self):
        small = {"payload": {**PAYLOAD, "amount_minor": 999_999}}
        self.assertNotIn("payload.amount_minor", visible_paths("competitor", small))

    def test_four_versions_cross_leak_zero(self):
        pkgs = self._export_all()
        full_paths = {f"payload.{k}" for k in PAYLOAD}

        def deep_strings(x):
            if isinstance(x, dict):
                for k, v in x.items():
                    yield k
                    yield from deep_strings(v)
            elif isinstance(x, list):
                for v in x:
                    yield from deep_strings(v)
            elif isinstance(x, str):
                yield x

        for role, pkg in pkgs.items():
            visible = set(pkg["disclosure"]["revealed_commitments"])
            hidden = full_paths - visible
            pkg_text = json.dumps(pkg, ensure_ascii=False)
            for path in hidden:
                field = path.removeprefix("payload.")
                value = PAYLOAD[field]
                self.assertNotIn(f'"{field}"', pkg_text, f"{role} 泄漏字段名 {field}")
                if isinstance(value, str):
                    self.assertNotIn(value, pkg_text, f"{role} 泄漏 {field} 的值")
                else:
                    vtxt = json.dumps(value, ensure_ascii=False)
                    self.assertNotIn(vtxt, pkg_text, f"{role} 泄漏 {field} 的值 {vtxt}")
                self.assertNotIn(path, pkg["disclosure"]["revealed_commitments"])

    def test_public_version_has_only_country_and_verifies(self):
        pkgs = self._export_all()
        self.assertEqual(set(pkgs["public"]["subject"]["payload"]), {"country"})
        r = verify_role_package(pkgs["public"], ANCHOR_KEY, DISCLOSURE_KEY)
        self.assertEqual(r["status"], "pass", r)

    def test_all_role_versions_verify_pass(self):
        for role, pkg in self._export_all().items():
            with self.subTest(role=role):
                r = verify_role_package(pkg, ANCHOR_KEY, DISCLOSURE_KEY)
                self.assertEqual(r["status"], "pass", r)
                names = [c["check"] for c in r["checks"]]
                for must in (
                    "chain_segment", "subject_on_chain", "inclusion_proof",
                    "anchor_commitment", "disclosure_manifest",
                    "field_commitments", "no_uncommitted_field",
                ):
                    self.assertIn(must, names)

    def test_tampered_revealed_value_rejected(self):
        pkg = self._export_all()["buyer"]
        pkg["subject"]["payload"]["amount_minor"] += 1
        r = verify_role_package(pkg, ANCHOR_KEY, DISCLOSURE_KEY)
        self.assertEqual(r["status"], "fail")
        self.assertIn("field_commitments", self._failed(r))

    def test_role_swap_rejected(self):
        pkg = self._export_all()["competitor"]
        pkg["disclosure"]["role"] = "regulator"
        r = verify_role_package(pkg, ANCHOR_KEY, DISCLOSURE_KEY)
        self.assertEqual(r["status"], "fail")
        self.assertIn("disclosure_manifest", self._failed(r))

    def test_hidden_field_injected_rejected(self):
        pkg = self._export_all()["public"]
        pkg["subject"]["payload"]["bidder_share"] = 0.99
        r = verify_role_package(pkg, ANCHOR_KEY, DISCLOSURE_KEY)
        self.assertEqual(r["status"], "fail")
        self.assertIn("no_uncommitted_field", self._failed(r))

    def test_wrong_disclosure_key_rejected(self):
        pkg = self._export_all()["competitor"]
        r = verify_role_package(pkg, ANCHOR_KEY, bytes.fromhex("aa" * 32))
        self.assertEqual(r["status"], "fail")

    def _failed(self, result):
        return {c["check"] for c in result["checks"] if not c["ok"]}


if __name__ == "__main__":
    unittest.main()