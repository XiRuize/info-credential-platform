"""C0/C1 —— EventEnvelope 构造与 schema 校验。"""

import pytest

from core.normalize import envelope, jcs, ulid


def _payload():
    return {"amount_minor": 1250000, "currency": "USD"}


def test_build_event_envelope_passes_schema():
    env = envelope.build_event_envelope(
        event_type="tender.discovered",
        actor_kind="system",
        actor_id="b1-adapter-oman-portal",
        subject_kind="tender",
        subject_id="T-2026-0001",
        payload=_payload(),
        sources=[
            {
                "url": "https://example.gov.om/tender/T-2026-0001",
                "captured_at": "2026-12-04T01:00:00Z",
                "snapshot_hash": jcs.sha256_of_canonical({"page": 1}),
            }
        ],
    )
    assert env["payload_hash"].startswith("sha256:")
    assert ulid.is_valid_ulid(env["event_id"])
    assert env["occurred_at"].endswith("Z")


def test_envelope_payload_hash_is_order_invariant():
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
    assert e1["payload_hash"] == e2["payload_hash"]


def test_envelope_rejects_bad_event_type():
    with pytest.raises(Exception):
        envelope.build_event_envelope(
            event_type="NotAValidType",
            actor_kind="system",
            actor_id="x",
            subject_kind="tender",
            subject_id="T-1",
            payload=_payload(),
        )


def test_envelope_rejects_unknown_actor_kind():
    with pytest.raises(Exception):
        envelope.build_event_envelope(
            event_type="payment.authorized",
            actor_kind="robot",  # schema 只允许 agent|user|system
            actor_id="x",
            subject_kind="order",
            subject_id="O-1",
            payload=_payload(),
        )


def test_new_ulid_unique_and_valid():
    ids = {ulid.new_id() for _ in range(1000)}
    assert len(ids) == 1000
    assert all(ulid.is_valid_ulid(i) for i in ids)
