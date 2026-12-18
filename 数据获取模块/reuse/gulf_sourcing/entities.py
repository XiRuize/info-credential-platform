"""企业实体解析：把同一条供应链上的多个来源合并成「一个实体」。

纪律：
    - 只做**确定性**归并：信用代码 / 海关注册码 / 归一化名称+国家；不做模糊匹配。
    - 同一名称但信用代码不同 → 不合并，记冲突（宁可不合，也不错合）。
    - 不猜、不补全任何字段。
    - 输出稳定：同一批输入无论顺序如何，实体 id 与归属一致。

用法：
    from pipeline.resolve.entities import resolve
    result = resolve(rows)   # rows: [{name, unified_social_credit, customs_reg_no, country, ...}]
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
from collections import defaultdict

# 去掉的名称后缀（归一化用）
_CN_SUFFIXES = ("股份有限公司", "有限责任公司", "有限公司", "集团有限公司")
# 英文后缀按词剥离，可连续剥（Co., Ltd. → 剥 ltd，再剥 co）
_EN_SUFFIX_TOKENS = frozenset({
    "ltd", "limited", "co", "inc", "corp", "corporation", "company", "llc",
    "gmbh", "plc", "sa", "s", "pte", "srl", "bv", "nv",
})
_TOKEN_SPLIT = re.compile(r"[^0-9a-z\u4e00-\u9fff]+")
_PUNCT = re.compile(r"[\s\u3000·．.\-_/\\()（）\[\]【】,，、;；:：'\"“”‘’]")
_CJK = re.compile(r"[\u4e00-\u9fff]")


def normalize_name(name: str | None) -> str:
    """名称归一化：全角转半角、小写、去中文公司后缀、剥英文后缀词、去标点空白。"""
    if not name:
        return ""
    text = unicodedata.normalize("NFKC", str(name)).lower().strip().rstrip(" .,")
    stripped = text
    for suffix in _CN_SUFFIXES:
        if stripped.endswith(suffix):
            stripped = stripped[: -len(suffix)]
            break
    tokens = [t for t in _TOKEN_SPLIT.split(stripped) if t]
    while tokens and tokens[-1] in _EN_SUFFIX_TOKENS:
        tokens.pop()
    return "".join(tokens)


def _clean(v) -> str:
    return str(v).strip() if v is not None else ""


def _entity_id(*, credit: str, customs: str, norm_name: str, country: str) -> str:
    if credit:
        basis = f"credit:{credit}"
    elif customs:
        basis = f"customs:{customs}"
    else:
        basis = f"name:{norm_name}|{country}"
    return hashlib.sha1(basis.encode("utf-8")).hexdigest()[:16]


class _UnionFind:
    def __init__(self, n: int) -> None:
        self.parent = list(range(n))

    def find(self, x: int) -> int:
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[max(ra, rb)] = min(ra, rb)


def resolve(rows: list[dict]) -> dict:
    """把多来源行归并成实体。rows 需要 name；可选 unified_social_credit/customs_reg_no/country。

    返回 {"entities": [...], "assignments": [...], "conflicts": [...], "stats": {...}}
    """
    valid: list[dict] = []
    skipped = 0
    for r in rows:
        if not isinstance(r, dict):
            skipped += 1
            continue
        name = _clean(r.get("name") or r.get("supplier_name") or r.get("org_name"))
        if not name:
            skipped += 1
            continue
        valid.append({
            "name": name,
            "name_en": _clean(r.get("name_en") or r.get("supplier_name_en")),
            "credit": _clean(r.get("unified_social_credit")),
            "customs": _clean(r.get("customs_reg_no")),
            "country": _clean(r.get("country")),
            "source_url": _clean(r.get("source_url")),
            "category": _clean(r.get("category")),
        })

    n = len(valid)
    uf = _UnionFind(n)
    norm = [normalize_name(r["name"]) for r in valid]

    by_credit: dict[str, int] = {}
    by_customs: dict[str, int] = {}
    by_name: dict[tuple[str, str], list[int]] = defaultdict(list)
    conflicts: list[dict] = []

    for i, r in enumerate(valid):
        if r["credit"]:
            if r["credit"] in by_credit:
                uf.union(i, by_credit[r["credit"]])
            else:
                by_credit[r["credit"]] = i
        if r["customs"]:
            if r["customs"] in by_customs:
                uf.union(i, by_customs[r["customs"]])
            else:
                by_customs[r["customs"]] = i
        by_name[(norm[i], r["country"])].append(i)

    # 同名同国家：仅当双方都没有互相矛盾的信用代码时才合并
    for (nm, _country), idxs in by_name.items():
        if len(idxs) < 2:
            continue
        codes = {valid[i]["credit"] for i in idxs if valid[i]["credit"]}
        if len(codes) > 1:
            conflicts.append({
                "type": "same_name_different_credit",
                "normalized_name": nm,
                "credit_codes": sorted(codes),
                "rows": [valid[i]["name"] for i in idxs],
            })
            continue
        for i in idxs[1:]:
            uf.union(idxs[0], i)

    groups: dict[int, list[int]] = defaultdict(list)
    for i in range(n):
        groups[uf.find(i)].append(i)

    entities: list[dict] = []
    assignments: list[dict] = []
    for _root, idxs in sorted(groups.items()):
        members = [valid[i] for i in idxs]
        credits = sorted({m["credit"] for m in members if m["credit"]})
        customs = sorted({m["customs"] for m in members if m["customs"]})
        countries = sorted({m["country"] for m in members if m["country"]})
        # 主名：出现次数最多，其次更长的（信息更全），最后字典序保证稳定
        counts: dict[str, int] = defaultdict(int)
        for m in members:
            counts[m["name"]] += 1
        primary = sorted(counts, key=lambda x: (-counts[x], -len(x), x))[0]
        eid = _entity_id(credit=credits[0] if credits else "",
                         customs=customs[0] if customs else "",
                         norm_name=norm[idxs[0]], country=countries[0] if countries else "")
        entity = {
            "entity_id": eid,
            "name": primary,
            "aliases": sorted(counts),
            "name_en": next((m["name_en"] for m in members if m["name_en"]), ""),
            "unified_social_credit": credits[0] if credits else "",
            "customs_reg_no": customs[0] if customs else "",
            "country": countries[0] if countries else "",
            "categories": sorted({m["category"] for m in members if m["category"]}),
            "source_urls": sorted({m["source_url"] for m in members if m["source_url"]}),
            "row_count": len(members),
            "normalized_name": normalize_name(primary),
        }
        entities.append(entity)
        for i in idxs:
            assignments.append({"index": i, "entity_id": eid})

    entities.sort(key=lambda e: e["entity_id"])
    assignments.sort(key=lambda a: a["index"])
    return {
        "entities": entities,
        "assignments": assignments,
        "conflicts": conflicts,
        "stats": {"rows": len(rows), "used": n, "skipped": skipped,
                  "entities": len(entities),
                  "conflicts": len(conflicts)},
    }
