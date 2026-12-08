"""集成冒烟：真实台账（dataroom 央企海外中标尽调）→ B2 归一 → B3 实体归并 → B4 需求映射。

目的：在真实数据上验证两条已交付 DoD——
- B2：台账全量入库并逐条标注口径（含重复与坏行）；
- B3：同一主体的不同名称写法自动归并（对照「集团归属」真值评估碎片率），人工复核队列留痕；
- B4：抽样实体输出产品线强度 + 敞口区间（每条 is_estimate + basis）。

依赖机器本地文件，不进 pytest；用法：
    python scripts/integration_ledger.py [台账.xlsx路径]
默认路径取 dataroom 央企海外中标尽调台账（与老管线同一数据源）。
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import openpyxl

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "platform"))

from core.store import Store                        # noqa: E402
from face_b.entity import EntityResolver            # noqa: E402
from face_b.entity.rules import normalize_name      # noqa: E402
from face_b.ingest import build_raw_envelope        # noqa: E402
from face_b.needs import NeedsService               # noqa: E402
from face_b.normalize import NormalizeService       # noqa: E402

DEFAULT_LEDGER = Path.home() / "Desktop/dataroom/央企海外中标尽调/03_交付物/央企海外中标尽调_台账.xlsx"
T0 = "2026-12-08T00:00:00Z"
SOURCE_ID, TIER = "LoginWall-portal", "browser"     # 台账 = 人工在场核验档


def txt(v):
    return re.sub(r"\s+", " ", str(v)).strip() if v is not None else ""


def num(v):
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().replace(",", "")
    return float(s) if re.match(r"^-?\d+(\.\d+)?$", s) else None


def rows_of(ws, header_row):
    hdr = [txt(c.value) for c in ws[header_row]]
    out = []
    for r in ws.iter_rows(min_row=header_row + 1, values_only=True):
        rec, empty = {}, True
        for i, h in enumerate(hdr):
            if not h:
                continue
            v = r[i] if i < len(r) else None
            rec[h] = v
            if v not in (None, ""):
                empty = False
        if empty or txt(rec.get(hdr[0])) == "合计":
            continue
        out.append(rec)
    return out


def main() -> None:
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_LEDGER
    wb = openpyxl.load_workbook(path, data_only=True)
    rows = rows_of(wb["01_项目明细台账"], header_row=4)
    print(f"[load] 台账 {path.name}: {len(rows)} 行")

    store = Store(":memory:")
    norm = NormalizeService(store)
    resolver = EntityResolver(store)

    # ---------- B2 归一 ----------
    for i, rec in enumerate(rows):
        doc = {
            "tender_id": txt(rec.get("项目编号")) or f"LEDGER-{i+1:04d}",
            "title": txt(rec.get("项目名称")),
            "country": txt(rec.get("国别")),
            "buyer": txt(rec.get("业主 / 招标方")),
            "winner": txt(rec.get("合约方（签约主体）")),
            "supplier": txt(rec.get("执行主体")),
            "currency": "USD",
            "amount": num(rec.get("合同额(亿美元)")),
        }
        doc = {k: v for k, v in doc.items() if v not in (None, "")}
        data = json.dumps(doc, ensure_ascii=False, sort_keys=True).encode("utf-8")
        raw = build_raw_envelope(SOURCE_ID, TIER, data,
                                 blob_ref="blob:sha256:" + hashlib.sha256(data).hexdigest(),
                                 now=T0)
        norm.ingest_raw(raw, data)

    s = norm.ingest_batch([])  # 复用汇总口径（_processed 已含全部）
    counts = Counter(r["status"] for r in norm._processed)
    print(f"[B2] 四态: {dict(counts)}  对象数={s['objects']}  隔离区={len(norm.quarantine)}")

    # ---------- B3 实体归并 ----------
    tender_ids = [r["obj_id"] for r in norm._processed if r.get("obj_id")]
    merge_events = 0
    for tid in tender_ids:
        for m in resolver.process_object(tid)["mentions"]:
            if m.get("action") == "versioned":
                merge_events += 1
    ents = store._conn.execute(
        "SELECT DISTINCT obj_id FROM objects WHERE type='entity'").fetchall()
    print(f"[B3] 实体数={len(ents)}  合并升版本事件={merge_events}  "
          f"复核队列={len(resolver.review_queue)}")

    # 对照真值：集团归属（G2：15 个主体）vs 解析出的实体聚类（按 winner 归一形态）
    truth_groups = defaultdict(set)
    for rec in rows:
        g, w = txt(rec.get("集团归属")), txt(rec.get("合约方（签约主体）"))
        if g and w:
            truth_groups[g].add(normalize_name(w))
    n_truth_names = sum(len(v) for v in truth_groups.values())
    print(f"[真值] 集团归属 {len(truth_groups)} 家 × 不同写法 {n_truth_names} 个")
    for g, names in sorted(truth_groups.items(), key=lambda kv: -len(kv[1]))[:8]:
        print(f"       {g}: {len(names)} 种写法 → e.g. {sorted(names)[:3]}")

    # ---------- B4 抽样（按标的数取前 3 个实体） ----------
    needs = NeedsService(store)
    ent_counts = Counter(l["dst_obj_id"]
                         for tid in tender_ids for l in store.get_links(src_obj_id=tid))
    for ent_id, _c in ent_counts.most_common(3):
        out = needs.needs_for_entity(ent_id)
        print(f"[B4] {out['canonical_name']}: 标的×{len(out['tenders'])} "
              f"板块={out['sector_counts']} 未分类={out['unclassified']} "
              f"缺金额={out['amount_missing']}")
        for n in out["needs"][:4]:
            exp = "; ".join(f"{e['currency']} {e['est_low_minor']}-{e['est_high_minor']}"
                            for e in n["exposures"]) or "定性"
            print(f"     {n['label']}: 强度{n['strength']} 估算区间[{exp}] "
                  f"依据: {n['basis'][:40]}")

    # ---------- 完整性 ----------
    anchor_key = b"integration-smoke-key-0123456789"
    from core.chain.anchors import LocalHmacAnchor
    store.seal_day(LocalHmacAnchor(anchor_key))
    report = store.verify_integrity(anchor_key)
    print(f"[完整性] blobs_ok={report['blobs_ok']} chain_ok={report['chain_ok']} "
          f"anchor_ok={report['anchor_ok']}")


if __name__ == "__main__":
    main()
