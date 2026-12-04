"""B1 三档接入 —— API 直读 / 反代批量 / 浏览器兜底，统一调度（README 第五节）。

职责边界：接入层只证明「我什么时候、从哪、拿到了什么字节」——
产 RawEnvelope（C0 schema）+ 原始字节进 Blob 区；哈希在归一（B2）后才算对象。

DoD：
- 三档各有真实 HTTP 源跑通（测试内起本地服务模拟门户行为）；
- 失败进日志并可重试（跨 run 重试，不把源标记死亡）；
- 同源同窗口不产生重复 raw（content_hash 幂等）；
- 渠道故障隔离：一个源挂了不阻塞其它源。
"""

from core.normalize import envelope as _env
from core.normalize import jcs, ulid
import hashlib

__all__ = ["build_raw_envelope", "IngestError", "content_hash_of"]


class IngestError(RuntimeError):
    """接入失败（网络/HTTP 状态/配置缺失/浏览器档缺人工在场）。"""


def content_hash_of(data: bytes) -> str:
    """接入层对整块原始字节算哈希（不决定对象边界）。"""
    return jcs.format_hash(hashlib.sha256(data).digest())


def build_raw_envelope(
    source_id: str,
    tier: str,
    data: bytes,
    blob_ref: str,
    capture_context: dict | None = None,
    degradation: dict | None = None,
    now: str | None = None,
) -> dict:
    """构造并 schema 校验 RawEnvelope。失败即抛（fail-closed，不带病产出）。"""
    env = {
        "raw_id": ulid.new_id(),
        "source_id": source_id,
        "channel_tier": tier,
        "fetched_at": now or _env.utc_now_iso(),
        "content_hash": content_hash_of(data),
        "blob_ref": blob_ref,
    }
    if capture_context is not None:
        env["capture_context"] = capture_context
    if degradation is not None:
        env["degradation"] = degradation
    _env.validate_against_schema(env, "raw_envelope.schema.json")
    return env
