"""B1 三档接入对外出口。"""

from face_b.ingest.base import IngestError, build_raw_envelope, content_hash_of
from face_b.ingest.adapters import (
    ADAPTERS_BY_TIER, ApiDirectAdapter, BrowserFallbackAdapter,
    ProbeQuarantine, ProxyBatchAdapter, SourceSpec, USER_AGENT,
)
from face_b.ingest.scheduler import IngestScheduler
from face_b.ingest.registry import (
    HANDLING_TIERS, DomainMismatch, PortalProbe, SourceEntry,
    SourceRegistry, UnregisteredSource, classify_failure,
)
from face_b.ingest.health import build_health_report, render_markdown, write_health_report

__all__ = [
    "IngestError", "ProbeQuarantine", "build_raw_envelope", "content_hash_of",
    "ADAPTERS_BY_TIER", "ApiDirectAdapter", "ProxyBatchAdapter",
    "BrowserFallbackAdapter", "SourceSpec", "USER_AGENT", "IngestScheduler",
    "HANDLING_TIERS", "PortalProbe", "SourceEntry", "SourceRegistry",
    "UnregisteredSource", "DomainMismatch", "classify_failure",
    "build_health_report", "render_markdown", "write_health_report",
]
