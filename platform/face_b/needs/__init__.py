"""B4 需求映射层：板块归类 → 产品线强度加权 → 敞口区间（估算，带依据）。"""

from face_b.needs.rules import (
    EPC_LIKE_SECTORS, EXPOSURE, PRODUCT_LINES, SECTOR_KEYWORDS, SECTOR_RULES,
    classify_sector, is_epc_like, sector_rule,
)
from face_b.needs.service import NeedsService

__all__ = [
    "NeedsService",
    "EPC_LIKE_SECTORS", "EXPOSURE", "PRODUCT_LINES", "SECTOR_KEYWORDS", "SECTOR_RULES",
    "classify_sector", "is_epc_like", "sector_rule",
]
