"""
pipeline/tender/deadline.py

假设：
1. 截标日期语义关键词包含：'截标', '截止', 'closing', 'deadline'。
2. 只有年份在 1900-2100 之间且符合 ISO 格式的日期即视为合法候选。
3. "约" 或 "(+ " 或 "(+天" 的出现即视为 approx=True。
4. "发布", "发布日", "published" 等词汇用于识别发布日期。
"""

from dataclasses import dataclass
from datetime import date
import re
from typing import List, Optional, Tuple

@dataclass(frozen=True)
class DeadlineInfo:
    date: Optional[date]
    approx: bool
    status: str
    reason: str

def _is_valid_date(y: int, m: int, d: int) -> bool:
    try:
        date(y, m, d)
        return True
    except ValueError:
        return False

def parse_deadline(raw: str | None) -> DeadlineInfo:
    """
    解析截标日期。
    失败行为：若输入格式错误或逻辑无法推断，返回 status='unknown' 的对象，不抛异常。
    """
    if not raw or not isinstance(raw, str) or not raw.strip():
        return DeadlineInfo(None, False, "unknown", "未注明截止日")

    # 1. 提取所有候选日期
    matches = list(re.finditer(r"(\d{4})-(\d{2})-(\d{2})", raw))
    candidates: List[Tuple[date, int]] = []
    for m in matches:
        y, m_val, d_val = map(int, m.groups())
        if _is_valid_date(y, m_val, d_val):
            candidates.append((date(y, m_val, d_val), m.start()))

    # 2. 检查 approx 标志
    approx = "约" in raw or "(+" in raw

    # 3. 定义关键词索引
    kw_set = ["截标", "截止", "closing", "deadline"]
    pub_set = ["发布", "发布日", "published"]
    
    def get_indices(text: str, patterns: List[str]) -> List[int]:
        found = []
        for p in patterns:
            start = 0
            while True:
                idx = text.find(p, start)
                if idx == -1: break
                found.append(idx)
                start = idx + 1
        return found

    kw_indices = get_indices(raw.lower(), kw_set)
    pub_indices = get_indices(raw.lower(), pub_set)
    
    # 辅助函数：判断日期是否紧邻发布词
    # 日期串本身长 10 个字符（YYYY-MM-DD）；关键词可能紧跟在它后面，
    # 所以按「关键词到日期区间 [pos, pos+10] 的距离」判断，而不是到起点的距离。
    def _near_date(pos: int, idx: int) -> bool:
        if pos <= idx <= pos + 10:
            return True
        return min(abs(idx - pos), abs(idx - (pos + 10))) <= 5

    def is_near_pub(pos: int) -> bool:
        return any(_near_date(pos, p) for p in pub_indices)

    def is_near_deadline(pos: int) -> bool:
        return any(_near_date(pos, k) for k in kw_indices)

    # 逻辑 A/B/C/D 判定
    # 若无截标词
    if not kw_indices:
        if len(candidates) == 1 and not is_near_pub(candidates[0][1]):
            # 只有单个日期且不紧邻发布词，采纳 (覆盖 B)
            return DeadlineInfo(candidates[0][0], approx, "ok", "")
        if len(candidates) > 0 and raw.strip()[0].isdigit():
            # 以数字开头的纯日期取第一个 (覆盖 C 末尾)
            return DeadlineInfo(candidates[0][0], approx, "ok", "")
        return DeadlineInfo(None, False, "unknown", "未注明截止日")

    # 若有截标词 (覆盖 C)
    last_kw = max(kw_indices)
    best_cand = None
    min_dist = float('inf')
    
    # 找离最后一个关键词最近的日期
    for c_date, c_pos in candidates:
        dist = abs(c_pos - last_kw)
        if dist < min_dist:
            min_dist = dist
            best_cand = c_date
    
    def _legacy_note() -> None:
        # 旧的内层 is_near_deadline 会遮蔽外层的区间判断，已移除。
        return None

    if best_cand and (not is_near_pub(next(c[1] for c in candidates if c[0] == best_cand))
                      or is_near_deadline(next(c[1] for c in candidates if c[0] == best_cand))):
        return DeadlineInfo(best_cand, approx, "ok", "")

    return DeadlineInfo(None, False, "unknown", "未注明截止日")

def classify(info: DeadlineInfo, as_of: date) -> str:
    """
    判定在招状态。
    输入：info(DeadlineInfo), as_of(date)
    输出：'open' / 'closed' / 'unknown'
    """
    if info.date is None:
        return "unknown"
    return "open" if info.date >= as_of else "closed"
