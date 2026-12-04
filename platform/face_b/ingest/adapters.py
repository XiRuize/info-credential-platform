"""三档适配器实现 —— 同一接口 fetch(source, sink, now) -> RawEnvelope dict。

sink: callable(bytes) -> blob_ref（由调用方注入，通常绑 Store.put_blob；
      不绑 Store 也可传收集函数，接入层不依赖存储实现）。
"""

from __future__ import annotations

import urllib.error
import urllib.request
from typing import Any, Callable

from core.normalize import ulid
from face_b.ingest.base import IngestError, build_raw_envelope

USER_AGENT = "citicup-icp-ingest/0.1 (public-data; rate-limited; no-captcha-bypass)"
# 采集声明（README 合规线）：只采公开可访问页面；控频；不绕过验证码/风控；遇拦截保留人工处理。
COLLECTION_POLICY = "只采公开可访问页面；控频；不绕过验证码/风控；遇拦截保留人工处理"


def _http_get(url: str, headers: dict[str, str] | None = None, timeout: float = 15.0) -> bytes:
    """标准库 GET，零额外依赖。HTTP 非 2xx / 网络异常统一抛 IngestError。"""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if not 200 <= resp.status < 300:
                raise IngestError(f"HTTP {resp.status} from {url}")
            return resp.read()
    except IngestError:
        raise
    except urllib.error.HTTPError as e:
        raise IngestError(f"HTTP {e.code} from {url}") from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise IngestError(f"网络失败 {url}: {e}") from e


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
    ):
        self.source_id = source_id
        self.url = url
        self.headers = headers
        self.mirror_url = mirror_url
        self.capture = capture
        self.min_interval_s = min_interval_s


class ApiDirectAdapter:
    """第一档：API 直读。响应体 + 请求指纹（UA/头）入 capture_context。"""

    tier = "api"

    def fetch(self, source: SourceSpec, sink: Callable[[bytes], str], now: str | None = None) -> dict:
        data = _http_get(source.url, source.headers)
        blob_ref = sink(data)
        return build_raw_envelope(
            source.source_id, self.tier, data, blob_ref, now=now,
            capture_context={"egress": "direct", "user_agent": USER_AGENT},
        )


class ProxyBatchAdapter:
    """第二档：反代批量。走 mirror_url；降级声明 level=mirror 必填。"""

    tier = "proxy"

    def fetch(self, source: SourceSpec, sink: Callable[[bytes], str], now: str | None = None) -> dict:
        if not source.mirror_url:
            raise IngestError(f"{source.source_id}: 反代档未配置 mirror_url")
        data = _http_get(source.mirror_url, source.headers)
        blob_ref = sink(data)
        return build_raw_envelope(
            source.source_id, self.tier, data, blob_ref, now=now,
            capture_context={"egress": "mirror", "user_agent": USER_AGENT},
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
