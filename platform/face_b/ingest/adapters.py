"""三档适配器实现 —— 同一接口 fetch(source, sink, now) -> RawEnvelope dict。

sink: callable(bytes) -> blob_ref（由调用方注入，通常绑 Store.put_blob；
      不绑 Store 也可传收集函数，接入层不依赖存储实现）。

抓取证据固化（借鉴 dataroom compliance/cache/meta.json 的口径）：
每次 HTTP 抓取记录 http_status / final_url / 重定向链 / 耗时 / TLS 证书指纹，
随 capture_context 进信封——出处不只是「我说我从哪抓的」，而是带证据的。
TLS 用默认上下文（链校验失败直接抛错，走不到信封产出），证据本身可信。
"""

from __future__ import annotations

import hashlib
import http.client
import ssl
import time
import urllib.error
import urllib.request
from typing import Any, Callable

from core.normalize import ulid
from face_b.ingest.base import IngestError, build_raw_envelope

USER_AGENT = "citicup-icp-ingest/0.1 (public-data; rate-limited; no-captcha-bypass)"
# 采集声明（README 合规线）：只采公开可访问页面；控频；不绕过验证码/风控；遇拦截保留人工处理。
COLLECTION_POLICY = "只采公开可访问页面；控频；不绕过验证码/风控；遇拦截保留人工处理"


class ProbeQuarantine(IngestError):
    """内容探针未过：原文已进 Blob 区（blob_ref），信封不产出，进隔离区。"""

    def __init__(self, message: str, blob_ref: str | None = None):
        super().__init__(message)
        self.blob_ref = blob_ref


# ---------- 抓取证据采集 ----------

_TLS_OBS: dict[str, Any] = {"cert": None, "der": None}
_REDIRECTS: list[dict[str, Any]] = []


class _ObservedHTTPSConnection(http.client.HTTPSConnection):
    """记录对端证书（默认上下文已完成链校验）。"""

    def connect(self) -> None:
        super().connect()
        try:
            _TLS_OBS["cert"] = self.sock.getpeercert() or {}
            _TLS_OBS["der"] = self.sock.getpeercert(binary_form=True)
        except ValueError:  # 握手尚未完成等边缘态
            pass


class _ObservedHTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req):  # noqa: D102 —— 覆写以注入观测连接
        return self.do_open(_ObservedHTTPSConnection, req, context=self._context)


class _RedirectRecorder(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _REDIRECTS.append({"code": code, "url": newurl})
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def tls_evidence(cert: dict | None, der: bytes | None) -> dict | None:
    """TLS 叶证书证据。http 连接（der 为 None）返回 None——明文明示，不假装有。"""
    if der is None:
        return None
    return {
        "verified": True,  # 默认上下文：链校验失败会直接抛，能到这说明已过校验
        "leaf_sha256": "sha256:" + hashlib.sha256(der).hexdigest(),
        "subject": str(cert.get("subject")) if cert else "",
        "issuer": str(cert.get("issuer")) if cert else "",
        "not_after": cert.get("notAfter") if cert else None,
    }


def _http_get_with_evidence(
    url: str, headers: dict[str, str] | None = None, timeout: float = 15.0
) -> tuple[bytes, dict]:
    """标准库 GET + 证据固化。HTTP 非 2xx / 网络异常统一抛 IngestError。"""
    _TLS_OBS["cert"] = None
    _TLS_OBS["der"] = None
    _REDIRECTS.clear()
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **(headers or {})})
    opener = urllib.request.build_opener(_RedirectRecorder(), _ObservedHTTPSHandler())
    t0 = time.perf_counter()
    try:
        with opener.open(req, timeout=timeout) as resp:
            if not 200 <= resp.status < 300:
                raise IngestError(f"HTTP {resp.status} from {url}")
            data = resp.read()
            status = resp.status
            final_url = resp.geturl()
    except IngestError:
        raise
    except urllib.error.HTTPError as e:
        raise IngestError(f"HTTP {e.code} from {url}") from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise IngestError(f"网络失败 {url}: {e}") from e
    evidence = {
        "http_status": status,
        "final_url": final_url,
        "redirects": list(_REDIRECTS),
        "duration_sec": round(time.perf_counter() - t0, 3),
        "tls": tls_evidence(_TLS_OBS["cert"], _TLS_OBS["der"]),
    }
    return data, evidence


def _probe_or_raise(source: "SourceSpec", data: bytes, blob_ref: str) -> None:
    """内容探针。失败时原文已在 Blob 区，抛 ProbeQuarantine（信封不产出）。"""
    if source.probe is None:
        return
    ok, failures = source.probe.run(data)
    if not ok:
        raise ProbeQuarantine(
            f"{source.source_id}: 探针未过（{'; '.join(failures)}），原文已保留于 {blob_ref}",
            blob_ref=blob_ref,
        )


class SourceSpec:
    """信源注册条目（对应 docs/ 信源清单）。"""

    def __init__(
        self,
        source_id: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        mirror_url: str | None = None,   # 反代档专用
        capture: Callable[[], tuple[bytes, dict]] | None = None,  # 浏览器档专用
        min_interval_s: float = 0.0,     # 控频
        probe: Any = None,               # 内容级真伪探针（PortalProbe），注册表可注入
    ):
        self.source_id = source_id
        self.url = url
        self.headers = headers
        self.mirror_url = mirror_url
        self.capture = capture
        self.min_interval_s = min_interval_s
        self.probe = probe


class ApiDirectAdapter:
    """第一档：API 直读。响应体 + 连接证据 + 请求指纹（UA/头）入 capture_context。"""

    tier = "api"

    def fetch(self, source: SourceSpec, sink: Callable[[bytes], str], now: str | None = None) -> dict:
        data, evidence = _http_get_with_evidence(source.url, source.headers)
        blob_ref = sink(data)
        _probe_or_raise(source, data, blob_ref)
        return build_raw_envelope(
            source.source_id, self.tier, data, blob_ref, now=now,
            capture_context={"egress": "direct", "user_agent": USER_AGENT, **evidence},
        )


class ProxyBatchAdapter:
    """第二档：反代批量。走 mirror_url；降级声明 level=mirror 必填。"""

    tier = "proxy"

    def fetch(self, source: SourceSpec, sink: Callable[[bytes], str], now: str | None = None) -> dict:
        if not source.mirror_url:
            raise IngestError(f"{source.source_id}: 反代档未配置 mirror_url")
        data, evidence = _http_get_with_evidence(source.mirror_url, source.headers)
        blob_ref = sink(data)
        _probe_or_raise(source, data, blob_ref)
        return build_raw_envelope(
            source.source_id, self.tier, data, blob_ref, now=now,
            capture_context={"egress": "mirror", "user_agent": USER_AGENT, **evidence},
            degradation={"level": "mirror", "reason": "本地出口被 WAF/DNS/TLS 拦截，经镜像批量拉取"},
        )


class BrowserFallbackAdapter:
    """第三档：浏览器兜底。capture 回调产出 (字节, 上下文)；人工在场为硬性要求。"""

    tier = "browser"

    def fetch(self, source: SourceSpec, sink: Callable[[bytes], str], now: str | None = None) -> dict:
        if source.capture is None:
            raise IngestError(f"{source.source_id}: 浏览器档未配置 capture 回调")
        data, context = source.capture()
        if not context.get("operator_present"):
            # fail-closed：浏览器档必须有人工在场记录，否则拒绝入库
            raise IngestError(f"{source.source_id}: 浏览器档缺人工在场记录（operator_present）")
        blob_ref = sink(data)
        _probe_or_raise(source, data, blob_ref)
        return build_raw_envelope(
            source.source_id, self.tier, data, blob_ref, now=now,
            capture_context={"operator_present": True, **context},
            degradation={"level": "manual", "reason": "登录墙/JS 壳/需人工过验证，浏览器兜底"},
        )


ADAPTERS_BY_TIER = {
    "api": ApiDirectAdapter(),
    "proxy": ProxyBatchAdapter(),
    "browser": BrowserFallbackAdapter(),
}
