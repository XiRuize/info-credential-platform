"""core.verifier —— C6 离线验证器。

DoD：**断网状态下能验**——输入证据包，输出 pass/fail 与逐条失败原因。
这是"不必信任平台"的证明，晚于它的一切都是装饰（README 排期注）。

组成：
- export.py：从 Store 导出证据包（Sigstore 结构风格）
- verify.py：Python 离线验证器（全量检查，含 JCS 复算）
- cli.py：命令行入口（零网络依赖，exit code 0=pass / 1=fail）
- web/：纯前端验真页（crypto.subtle + 内嵌 mini-JCS，不引任何外部资源）
"""

from .export import build_evidence_package
from .verify import verify_evidence_package

__all__ = ["build_evidence_package", "verify_evidence_package"]
