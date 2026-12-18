"""UN Comtrade 贸易数据抓取器。

硬约束说明：
1. preview 接口一次只能查 1 个年份（多传会返回 400），必须按单年拆分请求。
2. 服务端有严格速率限制（实测触发 429 时提示需等待 3 秒），必须做跨年节流与退避重试。
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

CATALOG_URL = "https://comtradeapi.un.org/public/v1/preview/C/A/HS"
PARTNER_NAMES = {
    0: "World", 156: "China", 276: "Germany", 380: "Italy",
    251: "France", 528: "Netherlands", 724: "Spain",
}
CSV_FIELDS = [
    "year", "reporter_code", "hs6", "partner_code", "partner_name",
    "flow", "net_wgt_kg", "cif_value_usd", "source_url", "fetched_at",
]


def build_url(reporter: int, year: int, partners: list[int], cmd_codes: list[str], flow: str) -> str:
    # preview 接口多传年份会直接报 400，必须在本地构造阶段拦截序列类型
    if isinstance(year, (list, tuple)) or not isinstance(year, int):
        raise ValueError("preview 接口一次仅支持单个年份整数")
    p_str = ",".join(str(p) for p in partners)
    c_str = ",".join(str(c) for c in cmd_codes)
    return f"{CATALOG_URL}?reporterCode={reporter}&period={year}&partnerCode={p_str}&cmdCode={c_str}&flowCode={flow}"


def normalize(data: dict, *, year: int, source_url: str, fetched_at: str) -> list[dict]:
    if not isinstance(data, dict) or "data" not in data:
        raise ValueError("响应缺少 data 字段，无法确认贸易数据完整性")
    if data.get("error"):
        raise ValueError(f"Comtrade 接口返回业务错误: {data['error']}")
    out: list[dict] = []
    for row in data["data"]:
        p_code = int(row["partnerCode"])
        # 严禁猜测未知国家名称，查不到映射时保留原始代码以备核查
        p_name = PARTNER_NAMES.get(p_code, f"UNKNOWN({p_code})")
        out.append({
            "year": int(year),
            "reporter_code": int(row["reporterCode"]),
            "hs6": str(row["cmdCode"]),
            "partner_code": p_code,
            "partner_name": p_name,
            "flow": str(row["flowCode"]),
            "net_wgt_kg": row["netWgt"],
            "cif_value_usd": row["primaryValue"],
            "source_url": source_url,
            "fetched_at": fetched_at,
        })
    return out


def _default_fetch(url: str, timeout: int) -> tuple[int, str]:
    # 携带浏览器 UA 避免被网关直接拦截
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace") if e.fp else ""
        return e.code, body


def fetch_year(*, reporter: int, year: int, partners, cmd_codes, flow: str = "M",
               fetch=None, sleep=time.sleep, retries: int = 3, cache_dir=None,
               timeout: int = 60) -> list[dict]:
    url = build_url(reporter, year, list(partners), list(cmd_codes), flow)
    now_iso = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    cache_file = None
    if cache_dir is not None:
        c_dir = Path(cache_dir)
        c_dir.mkdir(parents=True, exist_ok=True)
        p_key = "-".join(str(p) for p in partners)
        c_key = "-".join(str(c) for c in cmd_codes)
        cache_file = c_dir / f"comtrade_{reporter}_{year}_{p_key}_{c_key}_{flow}.json"
        if cache_file.exists():
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
            return normalize(cached["payload"], year=year, source_url=url, fetched_at=cached["fetched_at"])

    for attempt in range(retries + 1):
        try:
            status, body = _default_fetch(url, timeout) if fetch is None else fetch(url)
        except Exception as exc:
            if attempt >= retries:
                raise RuntimeError(f"网络请求异常且重试耗尽: {exc}") from exc
            sleep(5.0)
            continue

        if status == 200:
            payload_data = json.loads(body)
            records = normalize(payload_data, year=year, source_url=url, fetched_at=now_iso)
            if cache_file is not None:
                cache_file.write_text(json.dumps({"fetched_at": now_iso, "payload": payload_data}), encoding="utf-8")
            return records
        if status == 429:
            if attempt >= retries:
                raise RuntimeError(f"遭遇 429 限流且重试次数({retries})已用尽")
            # 提取服务端提示的退避秒数（实测通常为 3 秒），未匹配到则默认等 5 秒
            m = re.search(r"(\d+)\s*seconds?", body, re.IGNORECASE)
            sleep(float(m.group(1)) if m else 5.0)
            continue
        if 400 <= status < 500:
            raise RuntimeError(f"客户端请求参数错误({status})，放弃重试: {body}")
        if attempt >= retries:
            raise RuntimeError(f"服务端错误({status})且重试耗尽: {body}")
        sleep(5.0)
    raise RuntimeError("抓取意外终止")


def fetch_trade(*, years: list[int], reporter: int, partners, cmd_codes, flow: str = "M",
                fetch=None, sleep=time.sleep, min_interval: float = 6.0,
                cache_dir=None, retries: int = 3) -> list[dict]:
    results: list[dict] = []
    for idx, y in enumerate(years):
        # 跨年份请求之间主动节流，防止连续请求触发 429
        if idx > 0:
            sleep(min_interval)
        results.extend(fetch_year(
            reporter=reporter, year=y, partners=partners, cmd_codes=cmd_codes,
            flow=flow, fetch=fetch, sleep=sleep, retries=retries, cache_dir=cache_dir,
        ))
    return results


def write_csv(records: list[dict], path) -> int:
    out_path = Path(path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=CSV_FIELDS)
        writer.writeheader()
        writer.writerows(records)
    return len(records)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="UN Comtrade 贸易数据抓取工具")
    parser.add_argument("--years", nargs=2, type=int, required=True, metavar=("START", "END"))
    parser.add_argument("--reporter", type=int, required=True)
    parser.add_argument("--partners", nargs="+", type=int, required=True)
    parser.add_argument("--cmd", nargs="+", type=str, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--cache-dir", type=Path, default=None)
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else 2
    if args.years[0] > args.years[1]:
        return 2
    years = list(range(args.years[0], args.years[1] + 1))
    records = fetch_trade(
        years=years, reporter=args.reporter, partners=args.partners,
        cmd_codes=args.cmd, cache_dir=args.cache_dir,
    )
    write_csv(records, args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
