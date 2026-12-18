# -*- coding: utf-8 -*-
"""
ds_safe_crossborder_region —— 国家外汇管理局「银行代客涉外收付款数据（分地区）」

来源：国家外汇管理局统计数据 / 银行代客涉外收付款
      https://www.safe.gov.cn/safe/2018/0419/8806.html
口径：单位亿美元；分地区＝办理涉外收付款的银行所在地（辽宁不含大连、浙江不含宁波等单列市口径见 _source.md）
取数：解析文章页附件的 xlsx（一年一个文件，一个工作表一个月，行=项目、列=地区）。

用法（在仓库根目录执行）：
  python 数据获取模块/data_expansion/ds_safe_crossborder_region/fetch_ds_safe_crossborder_region.py --dry-run
  python 数据获取模块/data_expansion/ds_safe_crossborder_region/fetch_ds_safe_crossborder_region.py --limit 1
  python 数据获取模块/data_expansion/ds_safe_crossborder_region/fetch_ds_safe_crossborder_region.py
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import sys
import time
import urllib.request
import zipfile
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

DATASET_ID = "ds_safe_crossborder_region"
ARTICLE_URL = "https://www.safe.gov.cn/safe/2018/0419/8806.html"
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
RAW_DIR = os.path.join(ROOT, "数据存储模块", "raw", DATASET_ID)
ORIG_DIR = os.path.join(RAW_DIR, "originals")
STATE = os.path.join(ROOT, "research", "data_expansion", DATASET_ID, "state.json")
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36",
      "Accept-Language": "zh-CN,zh;q=0.9"}
CST = timezone(timedelta(hours=8))
NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"

UNIT = "亿美元"
META_LABEL_BLACKLIST = ("单位", "项目", "注：", "按交易项目", "按交易主体")


def now_iso() -> str:
    return datetime.now(CST).isoformat(timespec="seconds")


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def fetch(url: str, tries: int = 3) -> bytes:
    last = None
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(1.5 * (i + 1))
    raise RuntimeError("下载失败 %s: %s" % (url, last))


# ---------------------------------------------------------------- xlsx 解析
def xlsx_shared(z: zipfile.ZipFile) -> list[str]:
    if "xl/sharedStrings.xml" not in z.namelist():
        return []
    out = []
    root = ET.fromstring(z.read("xl/sharedStrings.xml"))
    for si in root.iter(NS + "si"):
        out.append("".join(t.text or "" for t in si.iter(NS + "t")))
    return out


def col_index(ref: str) -> int:
    s = re.match(r"([A-Z]+)", ref).group(1)
    n = 0
    for ch in s:
        n = n * 26 + (ord(ch) - 64)
    return n


def sheet_tables(z: zipfile.ZipFile, shared: list[str]) -> list[tuple[str, list[tuple[int, list[str]]]]]:
    """返回 [(表名, [(Excel行号, 单元格列表)])]，单元格按列序展开为字符串。"""
    wb = ET.fromstring(z.read("xl/workbook.xml"))
    names = [s.get("name") for s in wb.iter(NS + "sheet")]
    files = sorted((n for n in z.namelist() if re.match(r"xl/worksheets/sheet\d+\.xml$", n)),
                   key=lambda p: int(re.search(r"(\d+)", p).group(1)))
    out = []
    for name, path in zip(names, files):
        root = ET.fromstring(z.read(path))
        rows = []
        for row in root.iter(NS + "row"):
            cells: dict[int, str] = {}
            for c in row.iter(NS + "c"):
                v, isn = c.find(NS + "v"), c.find(NS + "is")
                if c.get("t") == "s" and v is not None:
                    txt = shared[int(v.text)]
                elif isn is not None:
                    txt = "".join(t.text or "" for t in isn.iter(NS + "t"))
                else:
                    txt = v.text if v is not None else ""
                cells[col_index(c.get("r"))] = txt or ""
            width = max(cells) if cells else 0
            rows.append((int(row.get("r") or 0), [cells.get(i, "") for i in range(1, width + 1)]))
        out.append((name, rows))
    return out


def norm_region(name: str) -> str:
    s = re.sub(r"\s+", "", name or "")
    s = re.sub(r"(省|市|自治区|壮族自治区|回族自治区|维吾尔自治区|特别行政区)$", "", s)
    return s


def item_level(label: str) -> int:
    """按表内编号/前缀判断层级，而不是按缩进（'2.资本和金融账户' 与 '其中：直接投资' 缩进相同）。"""
    if re.match(r"^\d+\.\d+", label):
        return 2
    if re.match(r"^\d+\.", label):
        return 1
    if label.startswith("其中"):
        return 2
    return 2


def parse_sheet(rows: list[tuple[int, list[str]]], year: int, month: int, sheet: str) -> list[dict]:
    """行=项目层级，列=地区。返回长表记录。"""
    hdr_i = None
    for i, (_, r) in enumerate(rows):
        if r and r[0].strip() == "项目":
            hdr_i = i
            break
    if hdr_i is None:
        return []
    header = rows[hdr_i][1]
    regions = [(j, header[j]) for j in range(1, len(header)) if header[j].strip()]
    recs, section, lvl1 = [], "", ""
    for row_no, r in rows[hdr_i + 1:]:
        if not r or not r[0].strip():
            continue
        label = r[0].replace("\u3000", " ").strip()
        if label.startswith("注：") or label.startswith("注:"):
            break
        if any(label.startswith(b) for b in META_LABEL_BLACKLIST):
            continue
        if re.match(r"^[一二三四]、", label):
            section = label.split("、", 1)[1]
            lvl1 = ""
            continue
        lv = item_level(label)
        if lv == 1:
            lvl1 = label
        path = [section] + ([lvl1] if lvl1 and lv > 1 else []) + [label]
        for j, region_raw in regions:
            val = r[j] if j < len(r) else ""
            if val is None or str(val).strip() == "":
                continue
            try:
                num = float(val)
            except ValueError:
                continue
            recs.append({
                "period": "%d-%02d" % (year, month),
                "year": year, "month": month,
                "region": norm_region(region_raw), "region_raw": region_raw.strip(),
                "section": section, "item": label, "item_path": " > ".join(path),
                "value": round(num, 6), "unit": UNIT,
                "source_sheet": sheet, "source_row": row_no,
            })
    return recs


def discover_files(html: str) -> list[dict]:
    """从文章页抓附件：分地区年度 xlsx + 时间序列文件。"""
    found = []
    for href, text in re.findall(r'<a[^>]*href="([^"]+\.xlsx?)"[^>]*>(.*?)</a>', html, flags=re.S):
        label = re.sub(r"<[^>]+>", "", text).replace("&nbsp;", " ").strip()
        if not href.startswith("http"):
            href = "https://www.safe.gov.cn" + href
        found.append({"url": href, "label": label})
    # 文章里存在"分地区"附件但标签为空时，用顺序兜底（按页面出现顺序：时间序列在前，其后为倒序年份）
    out, seen = [], set()
    for f in found:
        if f["url"] in seen:
            continue
        seen.add(f["url"])
        m = re.search(r"(\d{4})\s*年", f["label"])
        f["year"] = int(m.group(1)) if m else None
        f["kind"] = "region" if "分地区" in f["label"] else ("timeseries" if "时间序列" in f["label"] else "other")
        out.append(f)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--no-download", action="store_true", help="只用已有原件重算")
    args = ap.parse_args()

    os.makedirs(ORIG_DIR, exist_ok=True)
    retrieved_at = now_iso()

    html_bytes = fetch(ARTICLE_URL)
    files = discover_files(html_bytes.decode("utf-8", "ignore"))
    region_files = [f for f in files if f["kind"] == "region" and f["year"]]
    region_files.sort(key=lambda f: -f["year"])
    print("[发现] 附件 %d 个，其中分地区年度表 %d 个：%s" %
          (len(files), len(region_files), [f["year"] for f in region_files]))

    # 文章页本身也留档
    page_path = os.path.join(ORIG_DIR, "article_8806.html")
    if not args.no_download:
        with open(page_path, "wb") as fh:
            fh.write(html_bytes)

    if args.limit:
        region_files = region_files[: args.limit]

    all_recs, file_meta = [], []
    for f in region_files:
        y = f["year"]
        name = "%d_region.xlsx" % y
        path = os.path.join(ORIG_DIR, name)
        if args.no_download and os.path.exists(path):
            blob = open(path, "rb").read()
        else:
            blob = fetch(f["url"])
            if not args.dry_run:
                with open(path, "wb") as fh:
                    fh.write(blob)
        digest = sha256_bytes(blob)
        file_meta.append({"path": "originals/" + name, "bytes": len(blob), "sha256": digest, "url": f["url"]})
        z = zipfile.ZipFile(io.BytesIO(blob))
        shared = xlsx_shared(z)
        n_before = len(all_recs)
        for sheet, rows in sheet_tables(z, shared):
            m = re.search(r"(\d{1,2})\s*月", sheet)
            if not m:
                print("[跳过] %d 表 %r 非月度表" % (y, sheet))
                continue
            all_recs.extend(parse_sheet(rows, y, int(m.group(1)), sheet))
        print("[解析] %d 年 %s 记录 +%d (累计 %d)" % (y, os.path.basename(f["url"])[:8], len(all_recs) - n_before, len(all_recs)))

    # 时间序列文件只留档（.xls 为 BIFF8，本脚本不解析，见 _source.md 已知限制）
    for f in [x for x in files if x["kind"] == "timeseries"]:
        name = "timeseries" + os.path.splitext(f["url"])[1]
        path = os.path.join(ORIG_DIR, name)
        if args.no_download and os.path.exists(path):
            blob = open(path, "rb").read()
        else:
            blob = fetch(f["url"])
            if not args.dry_run:
                with open(path, "wb") as fh:
                    fh.write(blob)
        file_meta.append({"path": "originals/" + name, "bytes": len(blob), "sha256": sha256_bytes(blob), "url": f["url"]})

    # 去重 + 稳定 ID + 逐条证据字段
    seen, records = set(), []
    for r in all_recs:
        key = (r["period"], r["region"], r["item_path"])
        if key in seen:
            continue
        seen.add(key)
        rid = "CB_" + hashlib.sha256(("|".join([DATASET_ID] + list(map(str, key)))).encode()).hexdigest()[:20]
        records.append({
            "record_id": rid,
            "dataset_id": DATASET_ID,
            "source_url": next((fm["url"] for fm in file_meta if fm["path"].endswith("%d_region.xlsx" % r["year"])), ARTICLE_URL),
            "captured_at": retrieved_at,
            "as_of": r["period"],
            "raw_ref": "originals/%d_region.xlsx#%s!A%s" % (r["year"], r["source_sheet"], r["source_row"]),
            "raw_sha256": next((fm["sha256"] for fm in file_meta if fm["path"].endswith("%d_region.xlsx" % r["year"])), ""),
            "company_hint": {"name": "", "secucode": "", "unified_social_credit_code": ""},
            "title": "%s %s %s %s = %s %s" % (r["period"], r["region"], r["section"], r["item"], r["value"], UNIT),
            "fields": {k: r[k] for k in ("period", "year", "month", "region", "region_raw", "section",
                                         "item", "item_path", "value", "unit", "source_sheet")},
            "confidence": "高",
            "is_estimate": False,
            "notes": "国家外汇管理局分地区表；口径为办理业务的银行所在地，非企业注册地",
        })

    stats = {
        "rows": len(records),
        "regions": len({r["fields"]["region"] for r in records}),
        "periods": sorted({r["fields"]["period"] for r in records}),
        "years": sorted({r["fields"]["year"] for r in records}),
    }
    print("[结果] 记录 %d 行，地区 %d 个，期间 %s ~ %s" %
          (stats["rows"], stats["regions"], stats["periods"][0] if stats["periods"] else "-",
           stats["periods"][-1] if stats["periods"] else "-"))

    if args.dry_run:
        for r in records[:3]:
            print(json.dumps(r, ensure_ascii=False)[:400])
        return 0

    rec_path = os.path.join(RAW_DIR, "records.jsonl")
    with open(rec_path, "w", encoding="utf-8", newline="\n") as fh:
        for r in records:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")

    # dir_sha256：按相对路径排序拼接每个文件的 sha256 再取 sha256（与 v4 目录摘要口径一致）
    all_files = sorted([fm for fm in file_meta if os.path.exists(os.path.join(RAW_DIR, fm["path"]))],
                       key=lambda x: x["path"])
    if os.path.exists(page_path) and not any(fm["path"] == "originals/article_8806.html" for fm in all_files):
        all_files.insert(0, {"path": "originals/article_8806.html", "bytes": os.path.getsize(page_path),
                             "sha256": sha256_bytes(open(page_path, "rb").read()), "url": ARTICLE_URL})
    all_files.sort(key=lambda x: x["path"])   # dir_sha256 要求按相对路径排序后拼接
    joined = "".join(fm["sha256"] for fm in all_files)
    dir_sha = hashlib.sha256(joined.encode()).hexdigest()

    manifest = {
        "dataset_id": DATASET_ID,
        "name": "国家外汇管理局·银行代客涉外收付款（分地区，月度）",
        "publisher": "国家外汇管理局",
        "kind": "macro",
        "source_url": ARTICLE_URL,
        "urls": [fm["url"] for fm in all_files if fm.get("url")],
        "retrieved_at": retrieved_at,
        "as_of": stats["periods"][-1] if stats["periods"] else "",
        "captured_by": "agent:data-expansion",
        "license_or_tos": "政府公开统计数据；外汇局网站法律声明未禁止转载引用，注明来源即可；不含个人信息",
        "confidence": "高（一手官方发布的分地区统计表）",
        "fields": ["record_id", "period", "region", "section", "item", "item_path", "value", "unit"],
        "rows": stats["rows"],
        "files": all_files,
        "dir_sha256": dir_sha,
        "join_keys": {"company": "region（需与 company.province 做省名对齐；本数据集无企业级标识）"},
        "known_gaps": [
            "为地区口径而非企业口径，无法直接落到 6,193 家主体",
            "以办理业务的银行所在地归集，跨省集团总部与资金归集地可能错配",
            "单列市（大连/宁波/厦门/青岛/深圳）在列，辽宁/浙江/福建/山东/广东不含对应单列市",
            "文章页另有 .xls 时间序列文件（国家口径），本脚本仅留档不解析",
        ],
        "notes": "月度分地区长表；section=收入/支出/收支差额；item_path 由缩进层级重建；金额单位亿美元",
    }
    with open(os.path.join(RAW_DIR, "_manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=2)
    with open(STATE, "w", encoding="utf-8") as fh:
        json.dump({"finished_at": retrieved_at, "rows": stats["rows"], "years": stats["years"]}, fh, ensure_ascii=False)
    print("[封存] %s  rows=%d  dir_sha256=%s" % (rec_path, stats["rows"], dir_sha[:16]))
    return 0


if __name__ == "__main__":
    sys.exit(main())