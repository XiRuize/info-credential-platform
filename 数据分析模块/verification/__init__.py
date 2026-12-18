"""存证验真与角色披露（数据分析模块下属功能）。

包含历史分支 `feat/c1-jcs-hash` 的 C5–C6 能力：
- export：从存证 Store 导出可离线验证的完整证据包
- verify：Python 离线验证（对象哈希 → 哈希链 → Merkle → 锚点）
- disclosure：按角色裁剪 + 字段承诺 + 披露清单 HMAC
- cli / web：命令行与纯前端离线验真

依赖 `数据存储模块.attestation` 的规范化、链与存储实现。
"""

from .export import build_evidence_package
from .verify import verify_evidence_package
from .disclosure import (
    ROLES,
    ROLE_POLICIES,
    export_role_package,
    verify_role_package,
    visible_paths,
)

__all__ = [
    "build_evidence_package",
    "verify_evidence_package",
    "ROLES",
    "ROLE_POLICIES",
    "export_role_package",
    "verify_role_package",
    "visible_paths",
]