"""B3 实体解析层：提及抽取 → 规范化合并（fail-closed）→ 实体对象上链 → 提及链接。"""

from face_b.entity.resolver import EntityResolver
from face_b.entity.groups import GroupRegistryService
from face_b.entity.rules import (
    MENTION_ROLES, REVIEW_BAND_MIN, entity_confidence, merge_decision,
    normalize_name, similarity,
)

__all__ = [
    "EntityResolver", "GroupRegistryService",
    "MENTION_ROLES", "REVIEW_BAND_MIN",
    "entity_confidence", "merge_decision", "normalize_name", "similarity",
]
