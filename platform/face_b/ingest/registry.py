"""信源注册表 —— 信源真实性治理第一道闸（借鉴 dataroom 央企海外中标尽调脚本包）。

三个处置级别（对应数据源健康表口径）：
- ``official_direct``     官方直读级：纳入每日扫描；
- ``verify_individually`` 仅逐条核验：按条目人工复核后才采信；
- ``external_blocked``    外部阻塞：只登记、不补数据（登录墙/WAF/TLS 拦截），调度器拒跑。

fail-closed 三条铁律：
- 调度器未注册的信源 ID → 拒跑（unregistered）；
- 已注册信源的 URL/镜像域名与注册表不符 → 注册时即拒绝（domain_mismatch）；
- 内容探针未过 → 原文先进 Blob 区保留，信封不产出（quarantined）。

失败原因分类口径（dataroom）：403/406 记 WAF；超时/连接失败记出口侧阻断；
两者都**不等于站点失效**，换网络环境需重测——健康表据此标注处置。
"""

from __future__ import annotations

import re
import urllib.parse
from face_b.ingest.base import IngestError

__all__ = [
    "HANDLING_TIERS", "UnregisteredSource", "DomainMismatch",
    "PortalProbe", "SourceEntry", "SourceRegistry", "classify_failure",
]

HANDLING_TIERS = ("official_direct", "verify_individually", "external_blocked")


class UnregisteredSource(IngestError):
    """信源未在注册表登记（fail-closed）。"""


class DomainMismatch(IngestError):
    """URL 主机与注册表官方域名/镜像域名不符。"""


class PortalProbe:
    """内容级真伪探针：已知锚点必须命中、拦截页标记必须不出现。

    借鉴 tb_fetch.py 的纪律——每次抓取都先判定「拿到的是数据页还是风控页」；
    但不照搬其表单哈希复现（那是特定门户的接入手段，归属 B1 适配器实现）。
    """

    def __init__(
        self,
        must_contain: tuple[str, ...] = (),
        must_not_contain: tuple[str, ...] = (),
        id_pattern: str | None = None,
        name: str = "probe",
    ):
        self.name = name
        self.must_contain = tuple(must_contain)
        self.must_not_contain = tuple(must_not_contain)
        self.id_pattern = id_pattern

    def run(self, data: bytes) -> tuple[bool, list[str]]:
        """返回 (是否通过, 失败原因列表)。探针对字节流不抛异常，只判定。"""
        text = data.decode("utf-8", errors="replace")
        failures: list[str] = []
        for anchor in self.must_contain:
            if anchor not in text:
                failures.append(f"缺锚点 {anchor!r}")
        for marker in self.must_not_contain:
            if marker in text:
                failures.append(f"命中拦截标记 {marker!r}")
        if self.id_pattern is not None and not re.search(self.id_pattern, text):
            failures.append(f"官方编号格式不匹配 {self.id_pattern!r}")
        return (not failures), failures


class SourceEntry:
    """注册表条目：官方域名 + 处置级别 + 探针 + 镜像白名单。"""

    def __init__(
        self,
        source_id: str,
        official_domain: str,
        *,
        handling: str = "official_direct",
        mirror_domains: tuple[str, ...] = (),
        probe: PortalProbe | None = None,
        notes: str = "",
    ):
        if handling not in HANDLING_TIERS:
            raise ValueError(f"未知处置级别 {handling!r}，可选：{HANDLING_TIERS}")
        self.source_id = source_id
        self.official_domain = official_domain.lower()
        self.mirror_domains = {d.lower() for d in mirror_domains}
        self.handling = handling
        self.probe = probe
        self.notes = notes


class SourceRegistry:
    """注册表本体。调度器持有一个实例；不传则不启用治理（旧行为）。"""

    def __init__(self) -> None:
        self._entries: dict[str, SourceEntry] = {}

    def register(self, entry: SourceEntry) -> "SourceRegistry":
        self._entries[entry.source_id] = entry
        return self

    def get(self, source_id: str) -> SourceEntry | None:
        return self._entries.get(source_id)

    def require(self, source_id: str) -> SourceEntry:
        entry = self._entries.get(source_id)
        if entry is None:
            raise UnregisteredSource(f"信源 {source_id!r} 未在注册表登记（fail-closed）")
        return entry

    @staticmethod
    def hostname(url: str) -> str:
        return (urllib.parse.urlparse(url).hostname or "").lower()

    def check_url(self, entry: SourceEntry, url: str, *, mirror: bool = False) -> None:
        """校验 URL 主机归属。mirror=True 时校验镜像白名单。不符即抛 DomainMismatch。"""
        host = self.hostname(url)
        if mirror:
            if host not in entry.mirror_domains:
                raise DomainMismatch(
                    f"{entry.source_id}: 镜像主机 {host!r} 不在 mirror_domains 白名单内（fail-closed）"
                )
        elif host != entry.official_domain:
            raise DomainMismatch(
                f"{entry.source_id}: URL 主机 {host!r} ≠ 注册官方域名 {entry.official_domain!r}"
            )


def classify_failure(detail: str) -> str:
    """失败原因分类（dataroom 口径）：供健康表标注处置。

    - HTTP 403/406 → waf_blocked（WAF 拦截，不等于站点失效）；
    - HTTP 5xx    → server_error；
    - HTTP 4xx 其余 → client_error；
    - 网络失败/超时/连接重置 → egress_blocked（出口侧阻断，不等于站点失效）；
    - 其余 → other。
    """
    d = detail.lower()
    if re.search(r"http 40[36]", d):
        return "waf_blocked"
    if re.search(r"http 5\d\d", d):
        return "server_error"
    if re.search(r"http 4\d\d", d):
        return "client_error"
    if "网络失败" in detail or "timed out" in d or "timeout" in d or "reset" in d:
        return "egress_blocked"
    return "other"
