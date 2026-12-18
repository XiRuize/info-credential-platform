# -*- coding: utf-8 -*-
"""
ds_sse_freight_index —— 上海航运交易所 SCFI / CCFI 分航线运价指数（周度）

来源：上海航运交易所 https://www.sse.net.cn/index/singleIndex?indexType=scfi|ccfi
口径：页面只发布「上期 / 本期」两个时点的分航线值（单位 USD/TEU、USD/FEU 或指数点），
      故本数据集是**周度快照**，历史靠每周运行本脚本 `--append` 累积（幂等：同一 航线×期间 只留一条）。
用途：「运费」节点——单箱运费、运价波动、航线间价差。

用法：
  python research/data_expansion/ds_sse_freight_index/fetch_ds_sse_freight_index.py --dry-run
  python research/data_expansion/ds_sse_freight_index/fetch_ds_sse_freight_index.py --append   # 每周跑
"""
from __future__ import annotations

import argparse, hashlib, json, os, re, sys, time, urllib.request
from datetime import datetime, timedelta, timezone

DATASET_ID = "ds_sse_freight_index"
PAGES = {"scfi": "https://www.sse.net.cn/index/singleIndex?indexType=scfi",
         "ccfi": "https://www.sse.net.cn/index/singleIndex?indexType=ccfi"}
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
RAW_DIR = os.path.join(ROOT, "数据存储模块", "raw", DATASET_ID)
ORIG_DIR = os.path.join(RAW_DIR, "originals")
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36"}
CST = timezone(timedelta(hours=8))
NUM = re.compile(r"^-?\d+(?:\.\d+)?$")


def now_iso() -> str:
    return datetime.now(CST).isoformat(timespec="seconds")


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def get(url: str, tries: int = 3) -> bytes:
    last = None
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(1.5 * (i + 1))
    raise RuntimeError("下载失败 %s: %s" % (url, last))


def decode_html(blob: bytes) -> str:
    """站点为 UTF-8；个别老页面可能 GB18030，失败再回退。"""
    for enc in ("utf-8", "gb18030"):
        try:
            return blob.decode(enc)
        except UnicodeDecodeError:
            continue
    return blob.decode("utf-8", "ignore")


def cell_text(html: str) -> str:
    s = re.sub(r"<br\s*/?>", " ", html)
    s = re.sub(r"<[^>]+>", " ", s)
    s = s.replace("&nbsp;", " ").replace("\u3000", " ")
    return re.sub(r"\s+", " ", s).strip()


def parse_page(html: str, index_type: str):
    """返回 (periods, rows)。periods=(上期, 本期)。"""
    m = re.search(r"<table.*?</table>", html, re.S | re.I)
    if not m:
        return (), []
    table = m.group(0)
    periods = tuple(re.findall(r"(\d{4}-\d{2}-\d{2})", table)[:2])
    out, section = [], ""
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", table, re.S | re.I):
        cells = [cell_text(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S | re.I)]
        if not cells:
            continue
        name = cells[0]
        if not name:
            continue
        if re.match(r"^(分航线|分航段|Line Service|航线)", name, re.I):
            section = "分航线"
            continue
        if "综合指数" in name or "综合" in name:
            section = section or "综合"
        nums = [c for c in cells[1:] if NUM.match(c)]
        if len(nums) < 2:
            continue
        prev, cur = float(nums[-3]) if len(nums) >= 3 else float(nums[0]), float(nums[-2]) if len(nums) >= 3 else float(nums[1])
        chg = float(nums[-1]) if len(nums) >= 3 else None
        unit = cells[1] if len(cells) > 1 and not NUM.match(cells[1]) and cells[1] else ""
        weight = next((c for c in cells[1:] if c.endswith("%") and NUM.match(c[:-1])), "")
        out.append({"index_type": index_type, "section": section or "综合",
                    "route_raw": name, "unit": unit, "weight_pct": weight.replace("%", "") or None,
                    "prev": prev, "cur": cur, "change": chg})
    return periods, out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--append", action="store_true", help="与已有 records.jsonl 合并（按 航线×期间 去重）")
    args = ap.parse_args()

    os.makedirs(ORIG_DIR, exist_ok=True)
    captured = now_iso()
    files, new_records = [], []

    for it, url in PAGES.items():
        blob = get(url)
        html = decode_html(blob)
        name = "%s_%s.html" % (it, captured[:10])
        with open(os.path.join(ORIG_DIR, name), "wb") as fh:
            fh.write(blob)
        files.append({"path": "originals/" + name, "bytes": len(blob), "sha256": sha(blob), "url": url})
        periods, rows = parse_page(html, it)
        if len(periods) < 2:
            print("[警告] %s 未解析到两个时点：%s" % (it, periods))
            continue
        prev_p, cur_p = periods
        print("[%s] 上期=%s 本期=%s 解析 %d 行" % (it.upper(), prev_p, cur_p, len(rows)))
        for r in rows:
            raw = re.sub(r"\s+", " ", r["route_raw"]).strip()
            # 站点用私有区字体（PUA \ue000-\uf8ff）渲染部分汉字，属字体混淆：
            # 中文名不可靠，改以页面同时提供的英文航线名作 route 规范键
            en = re.search(r"\(([^)]*[A-Za-z][^)]*)\)", raw)
            if en:
                route = en.group(1).strip()
            elif "综合" in raw:
                route = "COMPREHENSIVE INDEX"      # 统一键风格，便于跨源 join
            else:
                route = re.sub(r"[\ue000-\uf8ff]", "", raw).strip()
            section = "综合" if ("综合" in raw or "Comprehensive" in raw) else "分航线"
            # 用"本期"作为主时点；同时保留上期，便于算周变动
            for period, val, kind in ((cur_p, r["cur"], "cur"), (prev_p, r["prev"], "prev")):
                rid = "FR_" + hashlib.sha256(("|".join([DATASET_ID, it, route, period])).encode()).hexdigest()[:20]
                new_records.append({
                    "record_id": rid, "dataset_id": DATASET_ID, "source_url": url,
                    "captured_at": captured, "as_of": period,
                    "raw_ref": "originals/%s#table[route=%s,period=%s]" % (name, route, period),
                    "raw_sha256": sha(blob),
                    "company_hint": {"name": "", "secucode": "", "unified_social_credit_code": ""},
                    "title": "%s %s %s = %s" % (it.upper(), route, period, val),
                    "fields": {"index_type": it.upper(), "section": section, "route": route,
                               "period": period, "value": val, "unit": r["unit"] or ("点" if it == "ccfi" else ""),
                               "weight_pct": float(r["weight_pct"]) if r["weight_pct"] else None,
                               "change": r["change"], "point_type": kind},
                    "confidence": "高", "is_estimate": False,
                    "notes": "上海航运交易所周度发布；同一条目在上期/本期各一行，point_type 区分",
                })
        time.sleep(0.5)

    if args.dry_run:
        for r in new_records[:4]:
            print(json.dumps(r, ensure_ascii=False)[:300])
        return 0

    rec_path = os.path.join(RAW_DIR, "records.jsonl")
    merged = {}
    if args.append and os.path.exists(rec_path):
        for line in open(rec_path, encoding="utf-8"):
            r = json.loads(line)
            merged[r["record_id"]] = r
    for r in new_records:
        merged[r["record_id"]] = r
    records = sorted(merged.values(), key=lambda r: (r["fields"]["period"], r["fields"]["index_type"], r["fields"]["route"]))

    with open(rec_path, "w", encoding="utf-8", newline="\n") as fh:
        for r in records:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")

    dir_sha = hashlib.sha256("".join(f["sha256"] for f in sorted(files, key=lambda x: x["path"])).encode()).hexdigest()
    periods = sorted({r["fields"]["period"] for r in records})
    manifest = {
        "dataset_id": DATASET_ID,
        "name": "上海航运交易所·SCFI / CCFI 分航线运价（周度快照）",
        "publisher": "上海航运交易所（SSE）",
        "kind": "macro",
        "source_url": "https://www.sse.net.cn/index/singleIndex?indexType=scfi",
        "urls": list(PAGES.values()),
        "retrieved_at": captured,
        "as_of": periods[-1] if periods else "",
        "captured_by": "agent:data-expansion",
        "license_or_tos": "公开发布的指数页面，注明出处可引用；指数版权归上海航运交易所",
        "confidence": "高",
        "fields": ["index_type", "section", "route", "period", "value", "unit", "weight_pct", "change", "point_type"],
        "rows": len(records),
        "files": files,
        "dir_sha256": dir_sha,
        "join_keys": {"route": "route 文本（无标准代码，需与港口/航线表人工映射）", "date": "period（周日/周五发布口径）"},
        "known_gaps": [
            "页面仅发布最近两期，历史需每周 `--append` 自建（本数据集当前只有 %d 个时点）" % len(periods),
            "航线为中文+英文名称，无标准航线代码，跨源对齐需人工映射",
            "SCFI 是集装箱现货指数，不含干散/油轮运价（BDI 需另源且多为付费）",
        ],
        "notes": "SCFI 单位多为 USD/TEU、USD/FEU；CCFI 为 1998=1000 的指数点，两者不可直接比较",
    }
    with open(os.path.join(RAW_DIR, "_manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=2)
    print("[封存] rows=%d 时点=%s dir_sha256=%s" % (len(records), periods, dir_sha[:16]))
    return 0


if __name__ == "__main__":
    sys.exit(main())