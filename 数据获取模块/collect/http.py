# -*- coding: utf-8 -*-
"""极简采集底座（兼容层）。

实现已上移到 ``数据获取模块.pipeline.httpc.HttpClient``（统一超时/退避/UA/哈希/失败记账），
本模块只保留旧的函数式接口，避免 ``数据获取模块/collect/*`` 与 ``数据获取模块/ingest/*``
里的历史脚本失效。

新代码请直接用 ``数据获取模块.pipeline.httpc.HttpClient``（可拿到 Response 原文与失败清单）。
"""
from __future__ import annotations

from typing import Any

from 数据获取模块.pipeline.httpc import (  # noqa: F401 - 兼容导出
    CST,
    UA,
    FetchError,
    HttpClient,
    Response,
    now_iso,
    qs,
    sha256_bytes,
)

_DEFAULT = HttpClient()


def fetch(url: str, *, data: bytes | None = None, headers: dict | None = None,
          timeout: int = 30, retries: int = 3, sleep: float = 0.15) -> tuple[bytes, dict]:
    """返回 (body, meta)。meta 含 url/status/captured_at/sha256/bytes。"""
    client = _DEFAULT
    if (timeout, retries, sleep) != (_DEFAULT.timeout, _DEFAULT.retries, _DEFAULT.sleep):
        client = HttpClient(timeout=timeout, retries=retries, sleep=sleep)
    resp = client.get(url, data=data, headers=headers)
    return resp.body, resp.meta


def fetch_json(url: str, **kw: Any) -> tuple[Any, dict]:
    body, meta = fetch(url, **kw)
    import json

    return json.loads(body.decode("utf-8-sig", "ignore")), meta