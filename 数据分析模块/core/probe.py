# -*- coding: utf-8 -*-
"""One-shot availability probe for every registered source.

The probe is deliberately shallow (one GET, no pagination, no retry storm) and
its result is cached to ``数据存储模块/cache/source_probe.json``. That single file is
what the product shows on the "信源健康" page, so the reader sees a timestamp and
an HTTP code instead of a claim.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from . import registry
from .net import Fetcher

# 只探"可自动采集"的源；bulk / derived / manual 的不探
PROBE_SKIP = {"gulf_portals", "a_share_master", "wealth_map", "chamber_ledger", "cninfo_patent"}


def run(*, save: bool = True, verbose: bool = True) -> dict[str, Any]:
    results: dict[str, Any] = {}
    for s in registry.SOURCES:
        if s.source_id in PROBE_SKIP:
            continue
        f = Fetcher(s.source_id, min_interval=0.6, timeout=25, retries=1, save=False)
        r = f.get(s.endpoint, suffix="probe")
        results[s.source_id] = {
            "status": r.status, "ms": r.elapsed_ms,
            "detail": (r.error or "")[:160],
            "at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            "url": s.endpoint,
        }
        if verbose:
            print("    probe %-22s %-4s %5sms %s" % (s.source_id, r.status or "ERR",
                                                     r.elapsed_ms, (r.error or "")[:40]), flush=True)
    if save:
        registry.save_probe(results)
    registry.apply_probe(results)
    registry.persist()
    return results


def snapshot() -> dict[str, Any]:
    data = registry.load_probe()
    registry.apply_probe(data)
    return {"probe": data, "summary": registry.summary(), "sources": registry.as_list()}