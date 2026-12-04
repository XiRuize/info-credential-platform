"""统一调度器 —— 注册源、控频、幂等去重、故障隔离、跨 run 重试。

每次 run_source 的结果都进 ingest_log（含失败原因）；失败的源不标记死亡，
下一次 run_all 自然重试。content_hash 幂等：同源同内容不产生重复 raw。
"""

from __future__ import annotations

import time
from typing import Any, Callable

from face_b.ingest.adapters import ADAPTERS_BY_TIER, SourceSpec
from face_b.ingest.base import IngestError


class IngestScheduler:
    def __init__(
        self,
        sink: Callable[[bytes], str] | None = None,
        clock: Callable[[], float] = time.time,
        max_attempts: int = 3,
    ):
        self.sink = sink or (lambda data: "blob:sha256:" + __import__("hashlib").sha256(data).hexdigest())
        self.clock = clock
        self.max_attempts = max_attempts
        self.sources: dict[str, SourceSpec] = {}
        self._last_fetch: dict[str, float] = {}
        self._seen: set[tuple[str, str]] = set()   # (source_id, content_hash)
        self.ingest_log: list[dict[str, Any]] = []

    def register(self, source: SourceSpec, tier: str) -> "IngestScheduler":
        if tier not in ADAPTERS_BY_TIER:
            raise ValueError(f"未知档位 {tier!r}，可选：{list(ADAPTERS_BY_TIER)}")
        self.sources[source.source_id] = source
        source._tier = tier  # noqa: SLF001 —— 调度器持有的注册信息
        return self

    def run_source(self, source_id: str, now: str | None = None) -> dict[str, Any]:
        """跑一个源：控频判定 → 带重试抓取 → 幂等判定 → 记日志。"""
        source = self.sources[source_id]
        tier = source._tier
        adapter = ADAPTERS_BY_TIER[tier]
        ts = self.clock()

        # 控频：未到间隔直接顺延（不算失败）
        last = self._last_fetch.get(source_id)
        if last is not None and ts - last < source.min_interval_s:
            return self._log(source_id, tier, "rate_limited",
                             f"距上次 {ts - last:.1f}s < min_interval {source.min_interval_s}s")

        error: str | None = None
        envelope: dict[str, Any] | None = None
        for attempt in range(1, self.max_attempts + 1):
            try:
                envelope = adapter.fetch(source, self.sink, now=now)
                error = None
                break
            except IngestError as e:
                error = f"attempt {attempt}: {e}"
                self._log(source_id, tier, "attempt_failed", error)
        if envelope is None:
            return self._log(source_id, tier, "failed", error or "unknown")

        # 幂等：同源同内容不产生重复 raw
        key = (source_id, envelope["content_hash"])
        if key in self._seen:
            return self._log(source_id, tier, "dedup",
                             f"content_hash {envelope['content_hash'][:19]}… 本窗口已接入")
        self._seen.add(key)
        self._last_fetch[source_id] = ts
        return self._log(source_id, tier, "ok", "接入成功", envelope=envelope)

    def run_all(self, now: str | None = None) -> dict[str, Any]:
        """跑全部源。单源异常互不影响（run_source 内部已兜底，双保险）。"""
        results: dict[str, dict[str, Any]] = {}
        for source_id in self.sources:
            try:
                results[source_id] = self.run_source(source_id, now=now)
            except Exception as e:  # pragma: no cover —— 防御性隔离
                results[source_id] = self._log(source_id, self.sources[source_id]._tier,
                                               "failed", f"调度器异常: {e}")
        return {
            "ok": [s for s, r in results.items() if r["status"] == "ok"],
            "dedup": [s for s, r in results.items() if r["status"] == "dedup"],
            "rate_limited": [s for s, r in results.items() if r["status"] == "rate_limited"],
            "failed": [s for s, r in results.items() if r["status"] == "failed"],
            "results": results,
        }

    def _log(self, source_id: str, tier: str, status: str, detail: str,
             envelope: dict[str, Any] | None = None) -> dict[str, Any]:
        entry: dict[str, Any] = {
            "source_id": source_id, "tier": tier, "status": status, "detail": detail,
        }
        if envelope is not None:
            entry["raw_envelope"] = envelope
        self.ingest_log.append(entry)
        return entry
