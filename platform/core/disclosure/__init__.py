"""C5 披露层 —— 同一证据包按角色裁剪导出，隐藏字段交叉泄漏为 0。

核心机制（字段级承诺，兼容 C6 离线验证）：

裁剪后的 payload 复算不出完整 obj_hash（哈希覆盖全部字段），
因此角色包不能走"内容全量复算"，改为：

  1. 每个被披露字段带承诺 sha256(JCS(value))；
  2. 平台披露密钥对 {obj_hash, role, commitments} 做 HMAC（manifest_mac），
     把"这些承诺属于链上该对象"这一断言绑定住；
  3. 验证器离线复算：被披露字段 → 承诺 → manifest_mac → 链上 obj_hash；
     隐藏字段既无值也无承诺，零信息泄漏。

角色（可见性递减）：regulator（全量）> buyer > competitor > public（仅元数据）。
"""

from core.disclosure.policy import ROLES, ROLE_POLICIES, visible_paths, path_get
from core.disclosure.export import export_role_package
from core.disclosure.verify import verify_role_package

__all__ = [
    "ROLES", "ROLE_POLICIES", "visible_paths", "path_get",
    "export_role_package", "verify_role_package",
]
