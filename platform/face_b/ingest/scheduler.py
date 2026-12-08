"""统一调度器 —— 注册源、控频、幂等去重、故障隔离、跨 run 重试、信源治理。

每次 run_source 的结果都进 ingest_log（含失败原因与 UTC 时点）；失败的源不标记死亡，
下一次 run_all 自然重试。content_hash 幂等：同源同内容不产生重复 raw。

信源治理（借鉴 dataroom 央企海外中标尽调脚本包）：
- 挂注册表时，register() 即校验官方域名/镜像白名单（fail-fast），未注册信源拒收；
- external_blocked 处置级别 → 只登记不补数据，调度器拒跑；
- 内容探针未过 → quarantined（原文已在 Blob 区保留，信封不产出）。

健康表：health_report() / write_health_report() 按数据源健康表口径汇总各源状态。
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import time
from typing import Any, Callable

from face_b.ingest.adapters import ADAPTERS_BY_TIER, SourceSpec
from face_b.ingest.adapters import ProbeQuarantine
from face_b.ingest.base import IngestError
from face_b.ingest.registry import SourceRegistry


class IngestScheduler:
    def __init__(
        self,
        sink: Callable[[bytes], str] | None = None,
        clock: Callable[[], float] = time.time,
        max_attempts: int = 3,
        registry: SourceRegistry | None = None,
    ):
        self.sink = sink or (lambda data: "blob:sha256:" + hashlib.sha256(data).hexdigest())
        self.clock = clock
        self.max_attempts = max_attempts
        self.registry = registry
        self.sources: dict[str, SourceSpec] = {}
        self._last_fetch: dict[str, float] = {}
        self._seen: set[tuple[str, str]] = set()   # (source_id, content_hash)
        self.ingest_log: list[dict[str, Any]] = []

    def register(self, source: SourceSpec, tier: str) -> "IngestScheduler":
        if tier not in ADAPTERS_BY_TIER:
            raise ValueError(f"未知档位 {tier!r}，可选：{list(ADAPTERS_BY_TIER)}")
        if self.registry is not None:
            # fail-fast：注册即校验，不让不合规信源等到 run 时才暴露
            entry = self.registry.require(source.source_id)
            if tier == "api":
                self.registry.check_url(entry, source.url)
            elif tier == "proxy":
                if not source.mirror_url:
                    raise IngestError(f"{source.source_id}: 反代档未配置 mirror_url")
                self.registry.check_url(entry, source.mirror_url, mirror=True)
            # browser 档主机随人工会话变化，以 operator_present + capture 上下文为准
            if entry.probe is not None:
                source.probe = entry.probe
        self.sources[source.source_id] = source
        source._tier = tier  # noqa: SLF001 —— 调度器持有的注册信息
        return self

    def run_source(self, source_id: str, now: str | None = None) -> dict[str, Any]:
        """跑一个源：治理判定 → 控频 → 带重试抓取 → 探针 → 幂等判定 → 记日志。"""
        if source_id not in self.sources:
            return self._log(source_id, "unknown", "unregistered",
                             "信源未在调度器注册（fail-closed）")
        source = self.sources[source_id]
        tier = source._tier
        adapter = ADAPTERS_BY_TIER[tier]
        entry = self.registry.get(source_id) if self.registry is not None else None
        if entry is not None and entry.handling == "external_blocked":
            return self._log(source_id, tier, "blocked",
                             f"外部阻塞源：只登记、不补数据（{entry.notes or 'dataroom 口径'}）")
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
            except ProbeQuarantine as e:
                # 探针失败：确定性内容问题，重试无意义；原文已保留，直接进隔离区
                return self._log(source_id, tier, "quarantined", str(e))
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
        summary: dict[str, Any] = {"results": results}
        for status in ("ok", "dedup", "rate_limited", "quarantined",
                       "blocked", "unregistered", "failed"):
            summary[status] = [s for s, r in results.items() if r["status"] == status]
        return summary

    def _iso_of(self, ts: Any) -> str | None:
        """clock 时点 → ISO 字符串；非数值 clock（测试桩）返回 None。"""
        if isinstance(ts, (int, float)):
            return _dt.datetime.fromtimestamp(ts, _dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        return None

    def _log(self, source_id: str, tier: str, status: str, detail: str,
             envelope: dict[str, Any] | None = None) -> dict[str, Any]:
        entry: dict[str, Any] = {
            "source_id": source_id, "tier": tier, "status": status, "detail": detail,
            "at": self._iso_of(self.clock()),
        }
        if envelope is not None:
            entry["raw_envelope"] = envelope
        self.ingest_log.append(entry)
        return entry
