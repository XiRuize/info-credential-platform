"""C0 —— 四个层间对象 schema 自检：schema 本身合法 + 示例实例可通过校验。"""

import pytest
import jsonschema

from core.normalize import envelope, ulid


SCHEMA_NAMES = [
    "event_envelope.schema.json",
    "raw_envelope.schema.json",
    "canonical_object.schema.json",
    "credential.schema.json",
]


@pytest.mark.parametrize("name", SCHEMA_NAMES)
def test_schema_is_valid_draft2020(name):
    schema = envelope.load_schema(name)
    jsonschema.Draft202012Validator.check_schema(schema)


def test_raw_envelope_example():
    from core.normalize import jcs, ulid

    raw = {
        "raw_id": ulid.new_id(),
        "source_id": "ADGPG-tender-portal",
        "channel_tier": "api",
        "fetched_at": "2026-12-04T01:30:00Z",
        "content_hash": jcs.sha256_of_canonical({"body": "raw-bytes-placeholder"}),
        "blob_ref": "blob:sha256:" + "ab" * 32,
    }
    envelope.validate_against_schema(raw, "raw_envelope.schema.json")


def test_credential_example():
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


def test_canonical_object_example():
    obj = {
        "obj_id": ulid.new_id(),
        "type": "tender",
        "version": 1,
        "koujing": {"kind": "active"},
        "confidence": "medium",
        "source_refs": [{"raw_id": ulid.new_id(), "snapshot_hash": "sha256:" + "22" * 32}],
    }
    envelope.validate_against_schema(obj, "canonical_object.schema.json")
