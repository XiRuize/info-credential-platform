"""B4 需求映射服务 —— 实体/集团 × 标的板块 → 产品线强度 + 敞口区间。

事实与估算严格分离（老管线设计约束，移植）：
- 板块、金额取自标的 payload（事实，L2 已上链）；板块归类器是确定性关键词匹配（可复算）；
- 需求强度、敞口区间是**估算**（行业经验系数，见 rules.py），每条带 is_estimate=True 与 basis 文本；
- 金额缺失不许补零：单列 amount_missing 计数，不参与求和；
- 多币种不折算：敞口按币种分组各自成区间（不发明汇率——G3 口径：敞口只能排序，不能做授信）；
- cash_mgmt 系数为 (0,0)：不折金额、按项目数定性 → 敞口输出空列表（与 basis 文本一致）。

实体 → 标的的关联走 B3 的 object_links（dst=entity）；集团聚合走 B3.5 的 member_of 链接
（成员实体的标的全部收拢到集团，去重后聚合——集团层不改变成员层的写法级证据）。
"""

from __future__ import annotations

from typing import Any

from face_b.needs.rules import (
    EXPOSURE, GUARANTEE_LABEL, PRODUCT_LINES, classify_sector, is_epc_like, sector_rule,
)


class NeedsService:
    def __init__(self, store):
        self.store = store

    # ------------------------------------------------------------------
    def needs_for_entity(self, entity_id: str) -> dict[str, Any]:
        """对单个（成员层）实体做需求映射。"""
        entity = self.store.get_object(entity_id)
        tender_ids = sorted({l["src_obj_id"] for l in self.store.get_links(dst_obj_id=entity_id)})
        return self._compute(entity, tender_ids)

    def needs_for_group(self, group_entity_id: str) -> dict[str, Any]:
        """对集团实体做需求映射：聚合全部成员实体的标的（去重）+ 集团直属标的。"""
        group = self.store.get_object(group_entity_id)
        if group["payload"].get("entity_kind") != "group":
            raise ValueError(f"不是集团实体: {group_entity_id}")
        # 集团直属标的（直连提及，排除 member_of——那是成员实体不是标的）+ 成员标的
        tender_ids = {l["src_obj_id"] for l in self.store.get_links(dst_obj_id=group_entity_id)
                      if l["role"] != "member_of"}
        for l in self.store.get_links(dst_obj_id=group_entity_id):
            if l["role"] == "member_of":
                for ml in self.store.get_links(dst_obj_id=l["src_obj_id"]):
                    tender_ids.add(ml["src_obj_id"])
        return self._compute(group, sorted(tender_ids))

    # ------------------------------------------------------------------
    def _compute(self, subject: dict[str, Any], tender_ids: list[str]) -> dict[str, Any]:
        weight: dict[str, int] = {}
        sector_counts: dict[str, int] = {}
        unclassified = 0
        amount_missing = 0
        # 按币种累计已知金额（整数最小单位），缺失单列不补零
        amounts_by_ccy: dict[str, int] = {}
        tenders: list[dict[str, Any]] = []

        for tid in tender_ids:
            tender = self.store.get_object(tid)
            payload = tender["payload"]
            sector = classify_sector(payload.get("title", ""))
            tenders.append({"obj_id": tender["obj_id"], "version": tender["version"],
                            "sector": sector})
            if sector:
                sector_counts[sector] = sector_counts.get(sector, 0) + 1
            else:
                unclassified += 1
            for line, level in sector_rule(sector).items():
                weight[line] = weight.get(line, 0) + level
            if "amount_minor" in payload:
                ccy = payload.get("currency", "USD")
                amounts_by_ccy[ccy] = amounts_by_ccy.get(ccy, 0) + payload["amount_minor"]
            else:
                amount_missing += 1

        # 强度排序（降序，同分按线名稳定序）；未被规则命中的产品线不硬塞
        needs: list[dict[str, Any]] = []
        for line, w in sorted(weight.items(), key=lambda kv: (-kv[1], kv[0])):
            lo, hi, basis = EXPOSURE[line]
            if line == "cash_mgmt":
                exposures: list[dict[str, Any]] = []   # 定性需求，不折金额（basis 已说明）
            else:
                exposures = [
                    {
                        "currency": ccy,
                        "est_low_minor": round(total * lo),
                        "est_high_minor": round(total * hi),
                    }
                    for ccy, total in sorted(amounts_by_ccy.items())
                ]
            needs.append({
                "line": line,
                "label": PRODUCT_LINES[line],
                "strength": w,
                "is_estimate": True,               # DoD：每条敞口都是估算
                "basis": basis,
                "exposures": exposures,
            })

        # 保函前置需求：存在 EPC/施工/装备类板块才置顶（运维类企业不硬塞）
        if any(t["sector"] and is_epc_like(t["sector"]) for t in tenders):
            lo, hi, basis = EXPOSURE["guarantee"]
            needs.insert(0, {
                "line": "guarantee",
                "label": GUARANTEE_LABEL,
                "strength": max(weight.values()) if weight else 1,
                "is_estimate": True,
                "basis": basis,
                "exposures": [
                    {
                        "currency": ccy,
                        "est_low_minor": round(total * lo),
                        "est_high_minor": round(total * hi),
                    }
                    for ccy, total in sorted(amounts_by_ccy.items())
                ],
            })

        return {
            "entity_id": subject["obj_id"],
            "entity_version": subject["version"],
            "canonical_name": subject["payload"]["canonical_name"],
            "entity_kind": subject["payload"].get("entity_kind", "operating"),
            "sector_counts": dict(sorted(sector_counts.items())),
            "unclassified": unclassified,
            "amount_missing": amount_missing,
            "needs": needs,
            "tenders": tenders,   # 证据链：本映射消费了哪些标的（可回溯 B3 链接）
        }
