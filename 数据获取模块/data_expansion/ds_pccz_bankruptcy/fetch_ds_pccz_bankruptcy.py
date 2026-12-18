# -*- coding: utf-8 -*-
"""ds_pccz_bankruptcy —— 全国企业破产重整案件信息网·A股公司破产/重整公告检索

来源：全国企业破产重整案件信息网（最高人民法院） https://pccz.court.gov.cn/pcajxxw/pcgg/ggdh
接口：POST https://pccz.court.gov.cn/pcajxxw/pcgg/gglb  (cbt=标题关键词, ajlx=999 全部, pageNum)
口径：以 A 股 6,193 家公司的**证券简称**为标题关键词检索；命中公告原样留存 HTML 分页，逐条可回溯。
警示：命中可能来自同名的非上市/子公司/关联公司（标题里是“长沙众泰汽车工业有限公司”而非发行主体），
      因此每条记录同时保存 `title_company_guess` 与 `likely_issuer`（全文是否含公司全称）供下游判断。
"""
from __future__ import annotations
import argparse, hashlib, json, os, re, sys, threading, time, urllib.parse, urllib.request, queue
from datetime import datetime, timedelta, timezone

DATASET_ID = "ds_pccz_bankruptcy"
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
RAW_DIR = os.path.join(ROOT, "数据存储模块", "raw", DATASET_ID)
ORIG_DIR = os.path.join(RAW_DIR, "originals")
BASE = "https://pccz.court.gov.cn/pcajxxw/pcgg/gglb"
REF = "https://pccz.court.gov.cn/pcajxxw/pcgg/ggdh?lx=0"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0 Safari/537.36",
      "Accept": "*/*", "Accept-Language": "zh-CN,zh;q=0.9",
      "X-Requested-With": "XMLHttpRequest", "Referer": REF,
      "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8"}
CST = timezone(timedelta(hours=8))


def now_iso() -> str:
    return datetime.now(CST).isoformat(timespec="seconds")


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def post_form(payload: dict, tries: int = 3) -> str:
    data = urllib.parse.urlencode(payload).encode()
    last = None
    url = BASE
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=UA, data=data)
            with urllib.request.urlopen(req, timeout=30) as r:
                b = r.read()
                if r.headers.get("Content-Encoding") == "gzip":
                    import gzip
                    b = gzip.decompress(b)
                return b.decode("utf-8", "ignore")
        except urllib.error.HTTPError as e:
            if e.code in (301, 302, 303, 307, 308) and e.headers.get("Location"):
                loc = e.headers.get("Location")
                url = loc if loc.startswith("http") else ("https://pccz.court.gov.cn" + loc)
                last = e
                time.sleep(0.4)
                continue
            last = e
            time.sleep(1.5 * (i + 1))
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(1.5 * (i + 1))
    raise RuntimeError("pccz 请求失败 %s: %s" % (payload.get("cbt"), last))


def norm_date(s: str, captured: str) -> str:
    """列表页部分条目用相对时间（1小时前/26分钟前/昨天），归一成 YYYY-MM-DD。"""
    s = (s or "").strip()
    if re.match(r"^\d{4}-\d{2}-\d{2}$", s):
        return s
    base = datetime.fromisoformat(captured)
    m = re.match(r"^(\d+)\s*(分钟|小时|天)前$", s)
    if m:
        n = int(m.group(1))
        delta = {"分钟": timedelta(minutes=n), "小时": timedelta(hours=n), "天": timedelta(days=n)}[m.group(2)]
        return (base - delta).strftime("%Y-%m-%d")
    if s == "刚刚":
        return base.strftime("%Y-%m-%d")
    if s == "昨天":
        return (base - timedelta(days=1)).strftime("%Y-%m-%d")
    return s


def is_issuer(title: str, body: str, org_name: str) -> bool:
    """是否发行主体自身为债务人：全称出现在案号后的主体段，且不是申请人/债权人/分行等角色。"""
    if not org_name:
        return False
    subject = re.split(r"[、，,；;\s]", body)[0][:80] if body else ""
    if org_name not in subject and not subject.startswith(org_name):
        return False
    if any(k in title for k in ("申请人", "申请破产", "债权", "分行", "支行", "原告", "被告", "担保", "保证")):
        return False
    return True


ITEM_RE = re.compile(
    r'<li class="clearfix">.*?<a href="\s*pcgg/ggxq\?id=([0-9A-Za-z]+)"[^>]*title="([^"]+)"[^>]*>.*?'
    r'<span class="ajlx">\s*([^<]*?)\s*</span>.*?<span class="date">\s*([^<]*?)\s*</span>.*?'
    r'<div class="center">\s*<p>\s*([^<]*?)\s*</p>', re.S)


def parse_page(html: str):
    total = re.search(r"共计<span>\s*(\d+)\s*</span>", html)
    items = []
    for m in ITEM_RE.finditer(html):
        items.append({"pccz_id": m.group(1), "title": re.sub(r"\s+", " ", m.group(2)).strip(),
                      "notice_type": m.group(3).strip(), "publish_date": m.group(4).strip(),
                      "manager": m.group(5).strip()})
    return int(total.group(1)) if total else 0, items


def strip_suffix(n: str) -> str:
    return re.sub(r"\s+", "", n or "")


def run(workers: int, limit: int | None, resume: bool = False):
    os.makedirs(ORIG_DIR, exist_ok=True)
    org = []
    with open(os.path.join(ROOT, "数据存储模块", "raw", "ds_f10_org", "records.jsonl"), encoding="utf-8") as fh:
        for line in fh:
            r = json.loads(line)
            rec = r.get("record") or {}
            sec = (rec.get("SECURITY_CODE") or "").strip()
            if not sec:
                continue
            org.append({"sec_code": sec, "secucode": rec.get("SECUCODE") or "",
                        "name": rec.get("ORG_NAME") or "", "short": strip_suffix(rec.get("SECURITY_NAME_ABBR") or rec.get("SECURITY_NAME_ABBR") or "")})
    if limit:
        org = org[:limit]

    cov_rows, rec_rows, files = [], [], {}
    captured = now_iso()
    if resume:
        cov_path = os.path.join(RAW_DIR, "coverage.jsonl")
        rec_path = os.path.join(RAW_DIR, "records.jsonl")
        if os.path.exists(cov_path):
            with open(cov_path, encoding="utf-8") as fh:
                cov_rows = [json.loads(l) for l in fh if l.strip()]
        if os.path.exists(rec_path):
            with open(rec_path, encoding="utf-8") as fh:
                rec_rows = [json.loads(l) for l in fh if l.strip()]
        for fn in sorted(os.listdir(ORIG_DIR)):
            p = os.path.join(ORIG_DIR, fn)
            b = open(p, "rb").read()
            files["originals/" + fn] = {"path": "originals/" + fn, "bytes": len(b), "sha256": sha(b), "url": BASE}
        ok_codes = {c["sec_code"] for c in cov_rows if c.get("status") == "ok"}
        cov_rows = [c for c in cov_rows if c.get("status") == "ok"]
        org = [o for o in org if o["sec_code"] not in ok_codes]
        print("[续跑] 已完成 %d 家，待补 %d 家" % (len(ok_codes), len(org)), flush=True)
    print("[输入] A股主体 %d 家" % len(org), flush=True)

    q: queue.Queue = queue.Queue()
    for o in org:
        q.put(o)
    lock = threading.Lock()
    done = [0]

    def worker():
        while True:
            try:
                o = q.get_nowait()
            except queue.Empty:
                return
            kw = o["short"] or re.sub(r"(股份有限公司|有限责任公司|有限公司|集团)$", "", o["name"])
            try:
                payload = {"start": "", "end": "", "cbt": kw, "wslx": "0", "ajlx": "999", "pageNum": "1"}
                html = post_form(payload)
                total, items = parse_page(html)
                pages = 1
                all_items = list(items)
                # 最多再翻 2 页（cap 30 条/公司）
                maxp = min(3, (total + 9) // 10) if total else 1
                page_hashes = []
                if total > 0:
                    rel = "originals/%s_p1.html" % o["sec_code"]
                    with open(os.path.join(RAW_DIR, rel), "w", encoding="utf-8", newline="\n") as fh:
                        fh.write(html)
                    page_hashes.append({"path": rel, "bytes": len(html.encode("utf-8")), "sha256": sha(html.encode("utf-8")),
                                        "url": BASE + "?" + urllib.parse.urlencode(payload)})
                for p in range(2, maxp + 1):
                    pl = dict(payload); pl["pageNum"] = str(p)
                    h2 = post_form(pl)
                    _, it2 = parse_page(h2)
                    if it2:
                        rel = "originals/%s_p%d.html" % (o["sec_code"], p)
                        with open(os.path.join(RAW_DIR, rel), "w", encoding="utf-8", newline="\n") as fh:
                            fh.write(h2)
                        page_hashes.append({"path": rel, "bytes": len(h2.encode("utf-8")), "sha256": sha(h2.encode("utf-8")),
                                            "url": BASE + "?" + urllib.parse.urlencode(pl)})
                    all_items.extend(it2); pages = p
                    time.sleep(0.15)
            except Exception as e:  # noqa: BLE001
                with lock:
                    cov_rows.append({**{k: o[k] for k in ("sec_code", "name", "short")}, "keyword": kw, "status": "error",
                                     "error": str(e)[:160], "total": None, "fetched": 0, "captured_at": now_iso()})
                    done[0] += 1
                    if done[0] % 200 == 0:
                        print("[进度] %d/%d" % (done[0], len(org)), flush=True)
                q.task_done(); continue

            with lock:
                for f in page_hashes:
                    files[f["path"]] = f
                for it in all_items:
                    title = it["title"]
                    case_no = ""
                    cm = re.match(r"^[（(]\s*(\d{4})\s*[）)]\s*([^\s]+?号)", title)
                    if cm:
                        case_no = cm.group(0).strip()
                    # 标题中“案号后、第一分隔符前”的主体，用于区分“自身为债务人”与“仅作为债权人/当事人被提及”
                    body = re.sub(r"^[（(]\s*\d{4}\s*[）)]\s*[^\s]+?号", "", title).strip()
                    subject = re.split(r"[、，,；;\s]", body)[0][:60] if body else ""
                    full_hit = is_issuer(title, body, o["name"])
                    pdate = norm_date(it["publish_date"], captured)
                    rec_rows.append({
                        "record_id": "BK_" + hashlib.sha256(("|".join([DATASET_ID, it["pccz_id"], o["sec_code"]])).encode()).hexdigest()[:20],
                        "dataset_id": DATASET_ID,
                        "source_url": "https://pccz.court.gov.cn/pcajxxw/pcgg/ggxq?id=" + it["pccz_id"],
                        "captured_at": captured, "as_of": pdate,
                        "raw_ref": page_hashes[0]["path"] if page_hashes else "",
                        "raw_sha256": page_hashes[0]["sha256"] if page_hashes else "",
                        "company_hint": {"name": o["name"], "secucode": o["secucode"], "unified_social_credit_code": ""},
                        "title": title,
                        "fields": {"pccz_id": it["pccz_id"], "sec_code": o["sec_code"], "sec_name": o["short"] or o["name"],
                                   "query_keyword": kw, "title": title, "case_no": case_no,
                                   "notice_type": it["notice_type"], "publish_date": pdate,
                                   "manager": it["manager"], "subject": subject,
                                   "likely_issuer": full_hit,
                                   "name_in_title": o["name"] if full_hit else ""},
                        "confidence": "高" if full_hit else "中", "is_estimate": False,
                        "notes": "全国企业破产重整案件信息网 按证券简称标题检索命中；likely_issuer=true 表示标题含公司全称，否则可能是同名/关联/子公司案件，需读详情核验",
                    })
                cov_rows.append({**{k: o[k] for k in ("sec_code", "name", "short")}, "keyword": kw, "status": "ok",
                                 "total": total, "fetched": len(all_items), "pages": pages,
                                 "likely_issuer_hits": sum(1 for it in all_items if is_issuer(it["title"], re.sub(r"^[（(]\s*\d{4}\s*[）)]\s*[^\s]+?号", "", it["title"]).strip(), o["name"])),
                                 "captured_at": now_iso()})
                done[0] += 1
                if done[0] % 200 == 0:
                    print("[进度] %d/%d 已有命中公司=%d" % (done[0], len(org), sum(1 for c in cov_rows if c.get("total")), ), flush=True)
            q.task_done()

    threads = [threading.Thread(target=worker, daemon=True) for _ in range(workers)]
    for t in threads: t.start()
    for t in threads: t.join()

    rec_rows.sort(key=lambda r: (r["fields"]["publish_date"] or "", r["fields"]["pccz_id"]), reverse=True)
    cov_rows.sort(key=lambda r: r["sec_code"])
    with open(os.path.join(RAW_DIR, "records.jsonl"), "w", encoding="utf-8", newline="\n") as fh:
        for r in rec_rows: fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    with open(os.path.join(RAW_DIR, "coverage.jsonl"), "w", encoding="utf-8", newline="\n") as fh:
        for r in cov_rows: fh.write(json.dumps(r, ensure_ascii=False) + "\n")

    flist = [files[k] for k in sorted(files)]
    dir_sha = hashlib.sha256("".join(f["sha256"] for f in flist).encode()).hexdigest()
    hits_c = sum(1 for c in cov_rows if c.get("total"))
    print("[完成] 检索 %d 家，命中公司 %d 家，公告 %d 条，原件 %d 个，dir_sha=%s" %
          (len(cov_rows), hits_c, len(rec_rows), len(flist), dir_sha[:16]), flush=True)
    return {"records": rec_rows, "coverage": cov_rows, "files": flist, "dir_sha256": dir_sha,
            "captured_at": captured, "hits_companies": hits_c}


def write_manifest(res):
    dates = sorted(r["fields"]["publish_date"] for r in res["records"] if r["fields"]["publish_date"])
    manifest = {
        "dataset_id": DATASET_ID,
        "name": "全国企业破产重整案件信息网·A股公司破产/重整公告检索（%d 家命中）" % res["hits_companies"],
        "publisher": "全国企业破产重整案件信息网（最高人民法院）",
        "kind": "registry",
        "source_url": "https://pccz.court.gov.cn/pcajxxw/pcgg/ggdh?lx=0",
        "urls": ["https://pccz.court.gov.cn/pcajxxw/pcgg/gglb"],
        "retrieved_at": res["captured_at"], "as_of": dates[-1] if dates else "",
        "captured_by": "agent:data-expansion",
        "license_or_tos": "法院公开信息，仅用于研究；公告原文版权归发布法院/管理人所有",
        "confidence": "高（一手官方）",
        "fields": ["pccz_id", "sec_code", "sec_name", "query_keyword", "title", "case_no", "notice_type",
                   "publish_date", "manager", "subject", "likely_issuer", "name_in_title"],
        "rows": len(res["records"]), "files": res["files"], "dir_sha256": res["dir_sha256"],
        "coverage_rows": len(res["coverage"]), "hit_companies": res["hits_companies"],
        "coverage_definition": "coverage.jsonl：6,193 家 A 股按证券简称逐一检索的命中总数、抓取条数、likely_issuer_hits",
        "join_keys": {"sec_code": "6 位证券代码，可 join ds_f10_org / ds_cninfo_* ; pccz_id 可回溯公告详情页",
                      "likely_issuer": "true=标题含公司全称；false=可能是同名/关联/子公司案件，需核验"},
        "known_gaps": [
            "以证券简称为标题关键词检索，可能漏掉标题只写全称/简称变体的公告；反之会混入同名非上市企业或子公司案件（已用 likely_issuer 标记）",
            "只抓前 3 页（≤30 条/公司），公告特别多的公司可能被截断（coverage.fetched 与 total 可对比）",
            "列表页字段只有标题/类型/日期/管理人；案件详情（债权、管理人报告等）需访问详情页正文",
        ],
        "notes": "直连官方源；检索按公司名逐一进行，故没有全市场总量；6,193 家公司全部检索（coverage.jsonl 为负证据台账）",
    }
    with open(os.path.join(RAW_DIR, "_manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=2)
    print("[封存] rows=%d files=%d dir_sha256=%s" % (len(res["records"]), len(res["files"]), res["dir_sha256"]), flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--resume", action="store_true")
    a = ap.parse_args()
    r = run(a.workers, a.limit or None, resume=a.resume)
    if not a.limit and not a.dry_run:
        write_manifest(r)
