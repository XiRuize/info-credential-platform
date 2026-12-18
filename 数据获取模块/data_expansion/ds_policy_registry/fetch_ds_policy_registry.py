# -*- coding: utf-8 -*-
"""
ds_policy_registry —— 政策与合规条文库（部委官方公告列表 + 关键页摘要）

来源（均为官方公开栏目）：
  A 财政部关税司·政策发布     http://gss.mof.gov.cn/gzdt/zhengcefabu/     （关税、税则委员会公告）
  B 商务部·贸易救济           http://trb.mofcom.gov.cn/                   （反倾销/反补贴/保障措施）
  C 国家税务总局·政策文件     https://www.chinatax.gov.cn/chinatax/n810341/n810755/index.html （税收公告）
  D 财政部会计司·准则制度     http://kjs.mof.gov.cn/                       （会计准则，若栏目可达）
  E 海关总署·政策法规         http://www.customs.gov.cn/                   （若可达）

产出：每条=一份公告/文件，带发文机关、文号、发布日期、生效日（可解析时）、原文链接、摘要片段、命中的主题词。
用途：给 ds_policy_state_machine 提供"依据"，也是政策突变信号的原始线索（新增公告=状态转移）。

用法：
  python 数据获取模块/data_expansion/ds_policy_registry/fetch_ds_policy_registry.py --dry-run
  python 数据获取模块/data_expansion/ds_policy_registry/fetch_ds_policy_registry.py --max-pages 2
"""
from __future__ import annotations

import argparse, hashlib, json, os, re, sys, time, urllib.request
from datetime import datetime, timedelta, timezone

DATASET_ID = "ds_policy_registry"
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
RAW_DIR = os.path.join(ROOT, "数据存储模块", "raw", DATASET_ID)
ORIG_DIR = os.path.join(RAW_DIR, "originals")
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0 Safari/537.36",
      "Accept-Language": "zh-CN,zh;q=0.9"}
CST = timezone(timedelta(hours=8))

SOURCES = [
    {"key": "mof_tariff", "name": "财政部关税司·政策发布", "category": "关税",
     "list": "http://gss.mof.gov.cn/gzdt/zhengcefabu/", "pages": ["", "index_1.htm", "index_2.htm"],
     "base": "http://gss.mof.gov.cn/gzdt/zhengcefabu/", "issuer": "国务院关税税则委员会/财政部"},
    {"key": "mofcom_remedy", "name": "商务部·贸易救济", "category": "贸易救济",
     "list": "http://trb.mofcom.gov.cn/", "pages": [""], "base": "http://trb.mofcom.gov.cn",
     "issuer": "商务部"},
    {"key": "chinatax", "name": "国家税务总局·政策文件", "category": "税收",
     "list": "https://www.chinatax.gov.cn/chinatax/n810341/n810755/index.html",
     "pages": ["", "index_1.html"], "base": "https://www.chinatax.gov.cn", "issuer": "国家税务总局/财政部"},
    {"key": "mof_accounting", "name": "财政部会计司", "category": "会计准则",
     "list": "http://kjs.mof.gov.cn/", "pages": [""], "base": "http://kjs.mof.gov.cn", "issuer": "财政部"},
]

# 主题词：用于给条文打标签 + 作为"政策突变信号"的监控词
KEYWORDS = ["关税", "税则", "反倾销", "反补贴", "保障措施", "出口退税", "出口管制", "两用物项",
            "配额", "许可证", "检验检疫", "原产地", "自贸协定", "零关税", "加征", "豁免",
            "会计准则", "增值税", "消费税", "外汇", "跨境", "制裁"]

DATE_RE = re.compile(r"(20\d{2})[-/年]?(\d{1,2})[-/月]?(\d{1,2})?")
DOCNO_RE = re.compile(r"(?:税委会公告|公告|通知|令)\s*[〔\[（(]?\s*(20\d{2})\s*[〕\]）)]?\s*第?\s*(\d+)\s*号")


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


def decode(blob: bytes) -> str:
    for enc in ("utf-8", "gb18030"):
        try:
            return blob.decode(enc)
        except UnicodeDecodeError:
            continue
    return blob.decode("utf-8", "ignore")


def date_from_url(url: str) -> str:
    m = re.search(r"(20\d{2})(\d{2})/t(20\d{2})(\d{2})(\d{2})", url)
    if m:
        return "%s-%s-%s" % (m.group(3), m.group(4), m.group(5))
    m = re.search(r"/(20\d{2})[-/](\d{1,2})[-/](\d{1,2})/", url)
    if m:
        return "%s-%02d-%02d" % (m.group(1), int(m.group(2)), int(m.group(3)))
    return ""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--max-pages", type=int, default=0)
    ap.add_argument("--detail-limit", type=int, default=25, help="抓多少条详情页提摘要")
    args = ap.parse_args()

    os.makedirs(ORIG_DIR, exist_ok=True)
    captured = now_iso()
    files, rows, source_status = [], [], []

    for src in SOURCES:
        pages = src["pages"][: args.max_pages] if args.max_pages else src["pages"]
        got = 0
        for pi, suffix in enumerate(pages):
            url = src["list"] if not suffix else src["list"].rstrip("/") + "/" + suffix
            try:
                blob = get(url)
            except Exception as e:  # noqa: BLE001
                source_status.append({"source": src["key"], "url": url, "status": "失败", "reason": str(e)[:80]})
                continue
            name = "%s_p%d.html" % (src["key"], pi + 1)
            with open(os.path.join(ORIG_DIR, name), "wb") as fh:
                fh.write(blob)
            files.append({"path": "originals/" + name, "bytes": len(blob), "sha256": sha(blob), "url": url})
            html = decode(blob)
            links = []
            for href, title in re.findall(r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', html, flags=re.S):
                t = re.sub(r"<[^>]+>", "", title).replace("&nbsp;", " ").strip()
                if len(t) < 8 or "京ICP" in t or "网站" in t:
                    continue
                if not re.search(r"(关税|税则|反倾销|反补贴|保障措施|退税|会计|准则|公告|通知|规定|办法)", t):
                    continue
                if href.startswith("./"):
                    href = src["base"].rstrip("/") + "/" + href[2:]
                elif href.startswith("/"):
                    href = src["base"].rstrip("/") + href
                elif not href.startswith("http"):
                    continue
                links.append({"title": t, "url": href})
            seen, uniq = set(), []
            for l in links:
                if l["url"] in seen:
                    continue
                seen.add(l["url"]); uniq.append(l)
            source_status.append({"source": src["key"], "url": url, "status": "可用", "links": len(uniq)})
            for i, l in enumerate(uniq):
                hits = [k for k in KEYWORDS if k in l["title"]]
                rows.append({
                    "source": src["key"], "source_name": src["name"], "category": src["category"],
                    "issuer": src["issuer"], "title": l["title"], "url": l["url"],
                    "pub_date": date_from_url(l["url"]), "keywords": hits,
                    "raw_ref": "originals/%s#link[%d]" % (name, i),
                    "raw_sha256": files[-1]["sha256"],
                })
                got += 1
            time.sleep(0.6)
        print("[%s] 抓到 %d 条" % (src["key"], got))

    # 去重（同 URL）
    uniq_rows, seen = [], set()
    for r in rows:
        if r["url"] in seen:
            continue
        seen.add(r["url"]); uniq_rows.append(r)

    # 详情页补摘要与生效日期（只取前 N 条，控制请求量）
    if args.detail_limit:
        for r in uniq_rows[: args.detail_limit]:
            try:
                blob = get(r["url"])
            except Exception:  # noqa: BLE001
                continue
            html = decode(blob)
            text = re.sub(r"<script.*?</script>", " ", html, flags=re.S | re.I)
            text = re.sub(r"<[^>]+>", " ", text)
            text = re.sub(r"\s+", " ", text).replace("&nbsp;", " ")
            m = DOCNO_RE.search(text[:3000])
            if m:
                r["doc_no"] = "第%s号" % m.group(2)
            eff = re.search(r"自\s*(20\d{2})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日起", text)
            if eff:
                r["effective_date"] = "%s-%02d-%02d" % (eff.group(1), int(eff.group(2)), int(eff.group(3)))
            body = re.sub(r"^.*?(正文|公告|通知)", "", text[:4000])
            r["excerpt"] = body[:220]
            r["detail_sha256"] = sha(blob)
            time.sleep(0.5)

    if args.dry_run:
        print(json.dumps(uniq_rows[:3], ensure_ascii=False, indent=1)[:1500])
        print(json.dumps(source_status, ensure_ascii=False))
        return 0

    records = []
    for r in uniq_rows:
        rid = "POL_" + hashlib.sha256(("|".join([DATASET_ID, r["url"]])).encode()).hexdigest()[:20]
        records.append({
            "record_id": rid, "dataset_id": DATASET_ID,
            "source_url": r["url"], "captured_at": captured, "as_of": r["pub_date"] or captured[:10],
            "raw_ref": r["raw_ref"], "raw_sha256": r["raw_sha256"],
            "company_hint": {"name": "", "secucode": "", "unified_social_credit_code": ""},
            "title": "%s（%s）" % (r["title"], r["pub_date"] or "未标注日期"),
            "fields": {"source": r["source"], "source_name": r["source_name"], "category": r["category"],
                       "issuer": r["issuer"], "doc_no": r.get("doc_no", ""), "pub_date": r["pub_date"],
                       "effective_date": r.get("effective_date", ""), "keywords": r["keywords"],
                       "excerpt": r.get("excerpt", ""), "url": r["url"],
                       "detail_sha256": r.get("detail_sha256", "")},
            "confidence": "高", "is_estimate": False,
            "notes": "部委官网公开公告列表条目；摘要仅取详情页首 220 字，全文以原文链接为准",
        })

    with open(os.path.join(RAW_DIR, "records.jsonl"), "w", encoding="utf-8", newline="\n") as fh:
        for r in records:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")

    dir_sha = hashlib.sha256("".join(f["sha256"] for f in sorted(files, key=lambda x: x["path"])).encode()).hexdigest()
    cats = {}
    for r in records:
        cats[r["fields"]["category"]] = cats.get(r["fields"]["category"], 0) + 1
    dates = sorted(d for d in (r["fields"]["pub_date"] for r in records) if d)
    manifest = {
        "dataset_id": DATASET_ID,
        "name": "政策与合规条文库（关税/贸易救济/税收/会计口径公告）",
        "publisher": "财政部关税司、商务部、国家税务总局等（多源）",
        "kind": "other",
        "source_url": SOURCES[0]["list"],
        "urls": [f["url"] for f in files],
        "retrieved_at": captured,
        "as_of": dates[-1] if dates else "",
        "captured_by": "agent:data-expansion",
        "license_or_tos": "政府公开信息，可引用并注明来源；不含个人信息",
        "confidence": "高（原文来自部委官网）",
        "fields": ["source", "category", "issuer", "doc_no", "pub_date", "effective_date", "keywords", "excerpt", "url"],
        "rows": len(records),
        "files": files,
        "dir_sha256": dir_sha,
        "join_keys": {"policy": "url（唯一）；category/keywords 用于与商品、产品线关联"},
        "source_status": source_status,
        "known_gaps": [
            "只抓列表页可见的前几页，非全量历史；深层归档需按栏目逐年翻页",
            "海关总署税则与监管条件未接入（页面为动态栏目，且历史上有 412 拦截）",
            "会计准则只取到栏目链接，未解析具体准则文本与生效日",
            "公告的'失效/废止'状态需人工核对，列表页不提供",
        ],
        "notes": "分类计数 %s；发布日期范围 %s ~ %s" % (cats, dates[0] if dates else "-", dates[-1] if dates else "-"),
    }
    with open(os.path.join(RAW_DIR, "_manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=2)
    print("[封存] rows=%d 分类=%s dir_sha256=%s" % (len(records), cats, dir_sha[:16]))
    return 0


if __name__ == "__main__":
    sys.exit(main())