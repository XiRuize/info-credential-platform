# -*- coding: utf-8 -*-
"""C1 规范化与对象校验测试：RFC 8785 JCS、ULID、Schema、EventEnvelope。"""

import json
import struct
import unittest

import jsonschema

from 数据存储模块.attestation.normalize import envelope, jcs, ulid


class TestJCS(unittest.TestCase):
    def test_rfc8785_combined_vector(self):
        raw = (
            '{"numbers":[333333333.33333329, 1E30, 4.50, 2e-3, '
            '0.000000000000000000000000001],'
            '"string":"\\u20ac$\\u000F\\u000aA\'\\u0042\\u0022\\u005c\\\\\\"\\/",'
            '"literals":[null, true, false]}'
        )
        obj = json.loads(raw)
        expected_string_value = "".join(
            ["€", "$", "\x0f", "\n", "A", "'", "B", '"', "\\", "\\", '"', "/"]
        )
        expected = json.dumps(
            {
                "literals": [None, True, False],
                "numbers": [333333333.3333333, 1e30, 4.5, 0.002, 1e-27],
                "string": expected_string_value,
            },
            separators=(",", ":"),
            ensure_ascii=False,
        )
        canon = jcs.canonicalize(obj)
        self.assertEqual(json.loads(canon), json.loads(expected))
        self.assertIn('"string":"€$\\u000f\\nA\'B\\"\\\\\\\\\\"/"', canon)

    def test_rfc8785_string_subsorting(self):
        raw = (
            '{"\\u20ac":"Euro Sign",'
            '"\\r":"Carriage Return",'
            '"\\ufb33":"Hebrew Letter Dalet With Dagesh",'
            '"1":"One",'
            '"\\ud83d\\ude00":"Emoji: Grinning Face",'
            '"\\u0080":"Control",'
            '"\\u00f6":"Latin Small Letter O With Diaeresis"}'
        )
        canon = jcs.canonicalize(json.loads(raw))
        self.assertEqual(
            list(json.loads(canon).keys()),
            ["\r", "1", "\x80", "ö", "€", "😀", "דּ"],
        )

    def test_rfc8785_number_table(self):
        vectors = [
            ("0000000000000000", "0"),
            ("8000000000000000", "0"),
            ("0000000000000001", "5e-324"),
            ("8000000000000001", "-5e-324"),
            ("7fefffffffffffff", "1.7976931348623157e+308"),
            ("ffefffffffffffff", "-1.7976931348623157e+308"),
            ("4340000000000000", "9007199254740992"),
            ("c340000000000000", "-9007199254740992"),
            ("44b52d02c7e14af5", "9.999999999999997e+22"),
            ("44b52d02c7e14af6", "1e+23"),
            ("44b52d02c7e14af7", "1.0000000000000001e+23"),
            ("444b1ae4d6e2ef4e", "999999999999999700000"),
            ("444b1ae4d6e2ef4f", "999999999999999900000"),
            ("444b1ae4d6e2ef50", "1e+21"),
            ("3eb0c6f7a0b5ed8c", "9.999999999999997e-7"),
            ("3eb0c6f7a0b5ed8d", "0.000001"),
            ("41b3de4355555553", "333333333.3333332"),
            ("41b3de4355555554", "333333333.33333325"),
            ("41b3de4355555555", "333333333.3333333"),
            ("41b3de4355555556", "333333333.3333334"),
            ("41b3de4355555557", "333333333.33333343"),
            ("becbf647612f3696", "-0.0000033333333333333333"),
            ("43143ff3c1cb0959", "1424953923781206.2"),
        ]
        for ieee754_hex, expected in vectors:
            with self.subTest(hex=ieee754_hex):
                value = struct.unpack(">d", bytes.fromhex(ieee754_hex))[0]
                self.assertEqual(jcs.canonicalize(value), expected)

    def test_non_finite_rejected(self):
        for bad in (float("nan"), float("inf"), float("-inf")):
            with self.subTest(value=bad), self.assertRaises(jcs.CanonicalizationError):
                jcs.canonicalize({"x": bad})

    def test_field_order_invariance_same_hash(self):
        a = {
            "amount_minor": 38525000000,
            "koujing": {"kind": "active", "detail": "在招"},
            "name": "Oman road tender",
            "is_estimate": False,
        }
        b = {
            "name": "Oman road tender",
            "is_estimate": False,
            "koujing": {"detail": "在招", "kind": "active"},
            "amount_minor": 38525000000,
        }
        ha = jcs.sha256_of_canonical(a)
        self.assertEqual(ha, jcs.sha256_of_canonical(b))
        self.assertTrue(ha.startswith("sha256:"))
        a["amount_minor"] += 1
        self.assertNotEqual(jcs.sha256_of_canonical(a), ha)

    def test_canonicalize_bytes_returns_utf8(self):
        blob = jcs.canonicalize_bytes({"k": "€"})
        self.assertIsInstance(blob, bytes)
        self.assertIn("€".encode("utf-8"), blob)


class TestSchemasAndEnvelope(unittest.TestCase):
    SCHEMA_NAMES = [
        "event_envelope.schema.json",
        "raw_envelope.schema.json",
        "canonical_object.schema.json",
        "credential.schema.json",
    ]

    def test_schema_is_valid_draft2020(self):
        for name in self.SCHEMA_NAMES:
            with self.subTest(schema=name):
                schema = envelope.load_schema(name)
                jsonschema.Draft202012Validator.check_schema(schema)

    def test_raw_envelope_example(self):
        raw = {
            "raw_id": ulid.new_id(),
            "source_id": "ADGPG-tender-portal",
            "channel_tier": "api",
            "fetched_at": "2026-12-04T01:30:00Z",
            "content_hash": jcs.sha256_of_canonical({"body": "raw-bytes-placeholder"}),
            "blob_ref": "blob:sha256:" + "ab" * 32,
        }
        envelope.validate_against_schema(raw, "raw_envelope.schema.json")

    def test_credential_example(self):
        cred = {
            "cred_id": ulid.new_id(),
            "obj_hash": "sha256:" + "11" * 32,
            "jcs_version": "RFC-8785",
            "sig": {"alg": "ES256", "value": "eyJhbGciOiJFUzI1NiJ9..fake"},
            "chain_seq": 0,
            "prev_hash": "genesis",
            "anchors": [{"kind": "opentimestamps", "ref": "ots:placeholder"}],
        }
        envelope.validate_against_schema(cred, "credential.schema.json")

    def test_canonical_object_example(self):
        obj = {
            "obj_id": ulid.new_id(),
            "type": "tender",
            "version": 1,
            "koujing": {"kind": "active"},
            "confidence": "medium",
            "source_refs": [{"raw_id": ulid.new_id(), "snapshot_hash": "sha256:" + "22" * 32}],
        }
        envelope.validate_against_schema(obj, "canonical_object.schema.json")

    def test_build_event_envelope_passes_schema(self):
        env = envelope.build_event_envelope(
            event_type="tender.discovered",
            actor_kind="system",
            actor_id="b1-adapter-oman-portal",
            subject_kind="tender",
            subject_id="T-2026-0001",
            payload={"amount_minor": 1250000, "currency": "USD"},
            sources=[{
                "url": "https://example.gov.om/tender/T-2026-0001",
                "captured_at": "2026-12-04T01:00:00Z",
                "snapshot_hash": jcs.sha256_of_canonical({"page": 1}),
            }],
        )
        self.assertTrue(env["payload_hash"].startswith("sha256:"))
        self.assertTrue(ulid.is_valid_ulid(env["event_id"]))
        self.assertTrue(env["occurred_at"].endswith("Z"))

    def test_envelope_payload_hash_is_order_invariant(self):
        kwargs = dict(
            event_type="payment.authorized",
            actor_kind="agent",
            actor_id="agent-1",
            subject_kind="order",
            subject_id="O-1",
            occurred_at="2026-11-30T05:00:00Z",
            event_id="01JZZZZZZZZZZZZZZZZZZZZZZZ",
        )
        e1 = envelope.build_event_envelope(payload={"a": 1, "b": {"c": 2, "d": 3}}, **kwargs)
        e2 = envelope.build_event_envelope(payload={"b": {"d": 3, "c": 2}, "a": 1}, **kwargs)
        self.assertEqual(e1["payload_hash"], e2["payload_hash"])

    def test_envelope_rejects_bad_event_type(self):
        with self.assertRaises(Exception):
            envelope.build_event_envelope(
                event_type="NotAValidType",
                actor_kind="system",
                actor_id="x",
                subject_kind="tender",
                subject_id="T-1",
                payload={"x": 1},
            )

    def test_envelope_rejects_unknown_actor_kind(self):
        with self.assertRaises(Exception):
            envelope.build_event_envelope(
                event_type="payment.authorized",
                actor_kind="robot",
                actor_id="x",
                subject_kind="order",
                subject_id="O-1",
                payload={"x": 1},
            )

    def test_new_ulid_unique_and_valid(self):
        ids = {ulid.new_id() for _ in range(1000)}
        self.assertEqual(len(ids), 1000)
        self.assertTrue(all(ulid.is_valid_ulid(i) for i in ids))


if __name__ == "__main__":
    unittest.main()