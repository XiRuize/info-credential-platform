"""角色披露策略 —— 允许字段路径（点分）+ 阈值释放。

路径均相对 subject，如 "payload.amount_minor"、"payload.bidder.name"。
allow: "*" 表示全量（仅监管方）；列表表示白名单。
thresholds: {路径: 最小值} —— 仅当字段值 >= 阈值时才释放（阈值释放）。
"""

from __future__ import annotations

from typing import Any

ROLES: tuple[str, ...] = ("regulator", "buyer", "competitor", "public")

# 演示策略：字段取自招标领域示例 payload。
#   title        标题（各角色可见）
#   country      国别（各角色可见）
#   amount_minor 金额（整数最小单位；buyer 恒可见，competitor 过阈值才见）
#   currency     币种
#   bidder_share 竞标者份额比例（仅监管方 + 招标方）
#   internal_note 内部备注（仅监管方）
ROLE_POLICIES: dict[str, dict[str, Any]] = {
    "regulator": {"allow": "*", "thresholds": {}},
    "buyer": {
        "allow": [
            "payload.title", "payload.country", "payload.currency",
            "payload.amount_minor", "payload.bidder_share",
        ],
        "thresholds": {},
    },
    "competitor": {
        "allow": ["payload.title", "payload.country", "payload.currency"],
        "thresholds": {"payload.amount_minor": 1_000_000},  # 大单才释放金额
    },
    "public": {"allow": ["payload.country"], "thresholds": {}},
}


def path_get(subject: dict[str, Any], path: str) -> Any:
    """按点分路径取值，缺失返回 _MISSING。"""
    cur: Any = subject
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return _MISSING
        cur = cur[part]
    return cur


class _Missing:
    def __repr__(self) -> str:  # pragma: no cover
        return "<missing>"


_MISSING = _Missing()


def visible_paths(role: str, subject: dict[str, Any]) -> list[str]:
    """解析某角色在给定 subject 上实际可见的字段路径（含阈值判定）。"""
    if role not in ROLES:
        raise ValueError(f"未知角色 {role!r}，可选：{ROLES}")
    policy = ROLE_POLICIES[role]
    allow = policy["allow"]
    thresholds = policy["thresholds"]
    # 候选路径 = 白名单 ∪ 阈值路径（阈值释放是"条件性新增字段"）
    paths = (list(allow) if allow != "*" else _all_payload_paths(subject))
    paths = list(dict.fromkeys(paths + list(thresholds)))
    out = []
    for path in paths:
        value = path_get(subject, path)
        if value is _MISSING:
            continue  # 字段不存在则无从披露
        if path in thresholds and value < thresholds[path]:
            continue  # 阈值未到，不释放
        out.append(path)
    return out


def _all_payload_paths(subject: dict[str, Any]) -> list[str]:
    """枚举 subject.payload 下全部叶子路径（含一层嵌套）。"""
    out: list[str] = []
    payload = subject.get("payload", {})
    for k, v in payload.items():
        if isinstance(v, dict):
            for k2, v2 in v.items():
                if isinstance(v2, dict):  # 只演示两层，够用
                    for k3 in v2:
                        out.append(f"payload.{k}.{k2}.{k3}")
                else:
                    out.append(f"payload.{k}.{k2}")
        else:
            out.append(f"payload.{k}")
    return out
