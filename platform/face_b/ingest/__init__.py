"""B1 三档接入对外出口。"""

from face_b.ingest.base import IngestError, build_raw_envelope, content_hash_of
from face_b.ingest.adapters import (
    ADAPTERS_BY_TIER, ApiDirectAdapter, BrowserFallbackAdapter,
    ProxyBatchAdapter, SourceSpec, USER_AGENT,
)
from face_b.ingest.scheduler import IngestScheduler

__all__ = [
    "IngestError", "build_raw_envelope", "content_hash_of",
    "ADAPTERS_BY_TIER", "ApiDirectAdapter", "ProxyBatchAdapter",
    "BrowserFallbackAdapter", "SourceSpec", "USER_AGENT", "IngestScheduler",
]
