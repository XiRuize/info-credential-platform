# -*- coding: utf-8 -*-
"""Polite HTTP layer with on-disk snapshots.

Design rules (mirrored in 数据获取模块/文档/信源分级-L1至L4与采集合规.md):

* every request is rate-limited per host; no concurrency against one origin;
* a WAF / captcha / login wall is recorded as ``blocked`` and never bypassed;
* the response body is written to ``数据存储模块/raw/<source>/<date>/`` before it is
  parsed, so a later rebuild can be replayed without touching the network;
* the returned object carries status, byte size, sha256 and snapshot path, which
  is exactly what the evidence row needs.
"""
from __future__ import annotations

import gzip
import hashlib
import io
import json
import os
import random
import socket
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import RAW_DIR

UA_DESKTOP = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)

_CTX = ssl.create_default_context()
_CTX.check_hostname = False
_CTX.verify_mode = ssl.CERT_NONE

# One gate per host for the whole process: threads share the pacing budget.
_GATE_LOCK = threading.Lock()
_HOST_GATE: dict[str, float] = {}


@dataclass
class Response:
    url: str
    status: int = 0
    body: bytes = b""
    error: str = ""
    elapsed_ms: int = 0
    sha256: str = ""
    snapshot: str = ""
    content_type: str = ""
    from_cache: bool = False
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.status == 200 and not self.error

    def text(self, encoding: str = "") -> str:
        if not self.body:
            return ""
        if encoding:
            return self.body.decode(encoding, "ignore")
        for enc in ("utf-8", "gb18030", "latin-1"):
            try:
                return self.body.decode(enc)
            except UnicodeDecodeError:
                continue
        return self.body.decode("utf-8", "ignore")

    def json(self) -> Any:
        txt = self.text().strip()
        if txt.startswith("\ufeff"):
            txt = txt[1:]
        return json.loads(txt)


class Fetcher:
    """Minimal, deliberately boring HTTP client."""

    def __init__(
        self,
        source_id: str,
        *,
        min_interval: float = 0.35,
        timeout: int = 30,
        retries: int = 2,
        save: bool = True,
        headers: dict[str, str] | None = None,
    ):
        self.source_id = source_id
        self.min_interval = min_interval
        self.timeout = timeout
        self.retries = retries
        self.save = save
        self.headers = {
            "User-Agent": UA_DESKTOP,
            "Accept": "*/*",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Accept-Encoding": "gzip, deflate",
            "Connection": "close",
        }
        if headers:
            self.headers.update(headers)
        self._last: dict[str, float] = {}
        self.requests = 0
        self.bytes = 0
        self.codes: dict[str, int] = {}
        self.blocked_reason = ""
        self.started_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()

    # -- politeness ------------------------------------------------------
    def _wait(self, host: str) -> None:
        """Cross-thread, cross-instance pacing.

        Each worker thread building its own ``Fetcher`` used to give every thread a
        private rate limiter, so N workers multiplied the request rate against the
        same host. The gate below is process-global per host: workers go faster only
        because pages are fetched concurrently, never because the site is hit harder.
        """
        with _GATE_LOCK:
            last = _HOST_GATE.get(host)
            if last is not None:
                gap = time.time() - last
                need = self.min_interval + random.uniform(0, 0.12)
                if gap < need:
                    time.sleep(need - gap)
            _HOST_GATE[host] = time.time()

    # -- snapshot --------------------------------------------------------
    def _snapshot(self, resp: Response, suffix: str) -> str:
        if not self.save:
            return ""
        day = datetime.now().strftime("%Y-%m-%d")
        folder = RAW_DIR / self.source_id / day
        folder.mkdir(parents=True, exist_ok=True)
        name = "%s_%s.%s" % (datetime.now().strftime("%H%M%S"), resp.sha256[:12], suffix)
        path = folder / name
        path.write_bytes(resp.body)
        with (folder / "index.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({
                "url": resp.url, "status": resp.status, "bytes": len(resp.body),
                "sha256": resp.sha256, "file": name, "at": datetime.now().isoformat(timespec="seconds"),
            }, ensure_ascii=False) + "\n")
        return str(path)

    # -- verbs -----------------------------------------------------------
    def fetch(
        self,
        url: str,
        *,
        data: bytes | str | dict[str, str] | None = None,
        headers: dict[str, str] | None = None,
        json_body: Any = None,
        suffix: str = "bin",
        method: str | None = None,
    ) -> Response:
        host = urllib.parse.urlsplit(url).netloc
        h = dict(self.headers)
        if headers:
            h.update(headers)
        payload: bytes | None = None
        if json_body is not None:
            payload = json.dumps(json_body, ensure_ascii=False).encode("utf-8")
            h.setdefault("Content-Type", "application/json;charset=UTF-8")
        elif isinstance(data, dict):
            payload = urllib.parse.urlencode(data).encode("utf-8")
            h.setdefault("Content-Type", "application/x-www-form-urlencoded; charset=UTF-8")
        elif isinstance(data, str):
            payload = data.encode("utf-8")
        elif isinstance(data, bytes):
            payload = data

        last_err = ""
        for attempt in range(self.retries + 1):
            self._wait(host)
            t0 = time.time()
            self.requests += 1
            try:
                req = urllib.request.Request(url, data=payload, headers=h, method=method)
                with urllib.request.urlopen(req, timeout=self.timeout, context=_CTX) as r:
                    raw = r.read()
                    enc = (r.headers.get("Content-Encoding") or "").lower()
                    if "gzip" in enc:
                        try:
                            raw = gzip.decompress(raw)
                        except OSError:
                            pass
                    resp = Response(
                        url=url, status=r.status, body=raw,
                        elapsed_ms=int((time.time() - t0) * 1000),
                        content_type=r.headers.get("Content-Type") or "",
                    )
                resp.sha256 = hashlib.sha256(resp.body).hexdigest()
                resp.snapshot = self._snapshot(resp, suffix)
                self.bytes += len(resp.body)
                self.codes[str(resp.status)] = self.codes.get(str(resp.status), 0) + 1
                return resp
            except urllib.error.HTTPError as e:
                code = e.code
                self.codes[str(code)] = self.codes.get(str(code), 0) + 1
                last_err = "HTTP %s" % code
                body = b""
                try:
                    body = e.read()[:4000]
                except Exception:
                    pass
                if code in (401, 403, 406, 412, 418, 451, 521, 522):
                    self.blocked_reason = "WAF/风控拦截 HTTP %s @%s" % (code, host)
                    return Response(url=url, status=code, body=body, error=last_err,
                                    elapsed_ms=int((time.time() - t0) * 1000))
                if code == 404:
                    return Response(url=url, status=404, body=body, error=last_err)
                if code in (429, 503):
                    time.sleep(1.5 * (attempt + 1))
                    continue
                return Response(url=url, status=code, body=body, error=last_err,
                                elapsed_ms=int((time.time() - t0) * 1000))
            except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError) as e:
                last_err = "%s: %s" % (type(e).__name__, str(e)[:90])
                time.sleep(0.8 * (attempt + 1))
            except Exception as e:  # noqa: BLE001 - recorded, never swallowed silently
                last_err = "%s: %s" % (type(e).__name__, str(e)[:90])
                break
        return Response(url=url, status=0, error=last_err)

    def get(self, url: str, **kw: Any) -> Response:
        return self.fetch(url, **kw)

    def post_form(self, url: str, data: dict[str, str], **kw: Any) -> Response:
        return self.fetch(url, data=data, **kw)

    def post_json(self, url: str, body: Any, **kw: Any) -> Response:
        return self.fetch(url, json_body=body, **kw)

    # -- bookkeeping -----------------------------------------------------
    def stats(self) -> dict[str, Any]:
        return {
            "source_id": self.source_id,
            "requests": self.requests,
            "bytes": self.bytes,
            "http_codes": self.codes,
            "blocked_reason": self.blocked_reason,
            "started_at": self.started_at,
            "min_interval": self.min_interval,
        }


def replay(snapshot_path: str) -> bytes:
    """Read a stored snapshot back (used by offline rebuilds and tests)."""
    p = Path(snapshot_path)
    if not p.exists():
        raise FileNotFoundError(snapshot_path)
    return p.read_bytes()


def gzip_bytes(data: bytes) -> bytes:
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb") as fh:
        fh.write(data)
    return buf.getvalue()