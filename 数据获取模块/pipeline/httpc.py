# -*- coding: utf-8 -*-
"""统一 HTTP 客户端：超时 / 退避重试 / UA / 响应哈希 / 抓取时间 / 失败记账。

纪律（与 数据获取模块/文档/信源清单.md、数据获取模块/文档/信源分级-L1至L4与采集合规.md 一致）：
- 只访问公开可读页面与接口，不处理验证码、不绕过风控；
- 403 / 404 / 412 视为「源侧拒绝」，只重试一次机会都不给，直接记失败；
- 429 / 5xx / 网络错误按指数退避重试 ``retries`` 次；
- 每个响应都返回 body 的 sha256 与 captured_at，供证据库复算。

``Response`` 是唯一出口：原文（body）与元信息（status/url/captured_at/sha256）一起交付，
避免下游「拿到数据但说不清什么时候从哪抓的」。
"""
from __future__ import annotations

import hashlib
import json
import random
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

CST = timezone(timedelta(hours=8))
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/122.0 Safari/537.36")

# 源侧「明确拒绝」的状态码：不重试，不换 UA，不绕防护
NO_RETRY = (403, 404, 412, 451)


def now_iso() -> str:
    return datetime.now(CST).replace(microsecond=0).isoformat()


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


class FetchError(RuntimeError):
    def __init__(self, url: str, reason: str, status: int = 0):
        super().__init__(reason)
        self.url = url
        self.reason = reason
        self.status = status

    def as_dict(self) -> dict[str, Any]:
        return {"url": self.url, "status": self.status, "error": self.reason, "at": now_iso()}


@dataclass
class Response:
    url: str
    status: int
    body: bytes
    captured_at: str
    sha256: str

    @property
    def size(self) -> int:
        return len(self.body)

    @property
    def meta(self) -> dict[str, Any]:
        return {"url": self.url, "status": self.status, "captured_at": self.captured_at,
                "sha256": self.sha256, "bytes": len(self.body)}

    def text(self, encoding: str = "utf-8-sig") -> str:
        return self.body.decode(encoding, "ignore")

    def json(self) -> Any:
        return json.loads(self.text())


@dataclass
class HttpClient:
    """有记账能力的会话。

    ``failures`` 是本次运行内的失败清单（URL/状态码/原因/时间），由 runner 写入
    state 与运行摘要；不做全局静默重试，失败必须可见。
    """

    timeout: int = 30
    retries: int = 3
    backoff: float = 0.6
    sleep: float = 0.15
    ua: str = UA
    max_bytes: int = 64 << 20
    requests: int = 0
    failures: list[dict[str, Any]] = field(default_factory=list)

    def get(self, url: str, *, data: bytes | None = None, headers: dict | None = None,
            timeout: int | None = None) -> Response:
        h = {"User-Agent": self.ua, "Accept": "*/*"}
        if headers:
            h.update(headers)
        last = "unknown"
        for attempt in range(max(1, self.retries)):
            try:
                req = urllib.request.Request(url, data=data, headers=h)
                with urllib.request.urlopen(req, timeout=timeout or self.timeout) as r:
                    body = r.read(self.max_bytes + 1)
                    if len(body) > self.max_bytes:
                        raise FetchError(url, f"响应超过 {self.max_bytes} 字节上限")
                    self.requests += 1
                    resp = Response(r.geturl(), r.status, body, now_iso(), sha256_bytes(body))
                    time.sleep(self.sleep + random.random() * self.sleep)
                    return resp
            except urllib.error.HTTPError as e:
                last = f"HTTP {e.code}"
                if e.code in NO_RETRY:
                    self.failures.append({"url": url, "status": e.code, "error": last, "at": now_iso()})
                    raise FetchError(url, last, e.code) from None
            except FetchError:
                raise
            except Exception as e:  # noqa: BLE001 - 采集侧统一记失败原因
                last = f"{type(e).__name__}: {e}"
            time.sleep(self.backoff * (2 ** attempt))
        self.failures.append({"url": url, "status": 0, "error": last, "at": now_iso()})
        raise FetchError(url, last)

    def get_json(self, url: str, **kw: Any) -> tuple[Any, Response]:
        resp = self.get(url, **kw)
        return resp.json(), resp


def qs(params: dict[str, Any]) -> str:
    return urllib.parse.urlencode(params)


# --- 兼容层：旧代码 ``from 数据获取模块.collect.http import fetch, fetch_json`` 继续可用
_DEFAULT = HttpClient()


def fetch(url: str, **kw: Any) -> tuple[bytes, dict]:
    resp = _DEFAULT.get(url, **kw)
    return resp.body, resp.meta


def fetch_json(url: str, **kw: Any) -> tuple[Any, dict]:
    data, resp = _DEFAULT.get_json(url, **kw)
    return data, resp.meta