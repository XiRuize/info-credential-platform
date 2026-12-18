# 假设：输入是无命名空间的 UN 综合名单 XML；不能把其他类型的 XML 当成空名单覆盖数据库。
# 可选原文属性缺失时存为 NULL，表示待核；本适配器不据此推断制裁结论。
# 既定表结构没有 actor 列，故保留调用参数，但不把操作者混入来源字段。

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from collections.abc import Callable
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

if __name__ == "__main__" and not __package__:
    # 直接按文件启动时，解释器的搜索起点是适配器目录，而不是仓库根目录。
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from pipeline.resolve.entities import normalize_name


URL = "https://scsanctions.un.org/resources/xml/en/consolidated.xml"
_SCHEMA = Path(__file__).resolve().parents[2] / "schema" / "008_sanctions.sqlite.sql"
_Fetch = Callable[[str], tuple[int, str]]
_NAME_PARTS = ("FIRST_NAME", "SECOND_NAME", "THIRD_NAME", "FOURTH_NAME")
_INSERT = """
    INSERT INTO sanctions_name (
        source, dataid, name, name_norm, entity_type, list_type,
        reference_number, listed_on, is_alias, fetched_at
    ) VALUES (
        :source, :dataid, :name, :name_norm, :entity_type, :list_type,
        :reference_number, :listed_on, :is_alias, :fetched_at
    )
"""


def _check_status(status: int) -> None:
    if not 200 <= status < 300:
        raise RuntimeError(f"获取 UN 综合名单失败：HTTP {status} ({URL})")


def fetch_xml(*, fetch: _Fetch | None = None, timeout: float = 90) -> str:
    """返回名单原文；可注入 fetch(url)，否则按 timeout 秒超时发起 GET。

    非 2xx 抛 RuntimeError，注入返回非文本抛 TypeError；连接和 UTF-8 解码错误向上传递。
    """
    if fetch is not None:
        status, text = fetch(URL)
        _check_status(status)
        if not isinstance(text, str):
            raise TypeError("fetch 必须返回 (HTTP 状态码, XML 文本)")
        return text

    request = urllib.request.Request(
        URL,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            )
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            _check_status(response.status)
            return response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        exc.close()
        raise RuntimeError(f"获取 UN 综合名单失败：HTTP {exc.code} ({URL})") from exc


def _field(node: ET.Element, tag: str) -> str | None:
    return (node.findtext(tag) or "").strip() or None


def parse_list(xml_text: str) -> list[dict]:
    """从名单文本返回按 (dataid, name_norm) 去重的名称记录。

    XML 语法或名单结构错误抛 ValueError；缺少主名或 DATAID 的条目按契约跳过。
    """
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise ValueError(f"UN 综合名单 XML 无法解析：{exc}") from exc

    if root.tag != "CONSOLIDATED_LIST" or (
        root.find("INDIVIDUALS") is None and root.find("ENTITIES") is None
    ):
        raise ValueError("缺少 UN 综合名单根元素或名单分组")

    records = []
    seen = set()
    for path, alias_tag, entity_type in (
        ("INDIVIDUALS/INDIVIDUAL", "INDIVIDUAL_ALIAS", "individual"),
        ("ENTITIES/ENTITY", "ENTITY_ALIAS", "entity"),
    ):
        for entry in root.iterfind(path):
            dataid = _field(entry, "DATAID")
            name = " ".join(filter(None, (_field(entry, tag) for tag in _NAME_PARTS)))
            if not dataid or not name:
                continue

            common = {
                "source": "UN",
                "dataid": dataid,
                "entity_type": entity_type,
                "list_type": _field(entry, "UN_LIST_TYPE"),
                "reference_number": _field(entry, "REFERENCE_NUMBER"),
                "listed_on": _field(entry, "LISTED_ON"),
            }
            # 主名优先，避免同一条目中仅标点不同的别名遮蔽主名身份。
            names = [(name, 0)]
            for alias in entry.iterfind(f"{alias_tag}/ALIAS_NAME"):
                alias_name = (alias.text or "").strip()
                if alias_name:
                    names.append((alias_name, 1))

            for display_name, is_alias in names:
                name_norm = normalize_name(display_name)
                key = (dataid, name_norm)
                if key in seen:
                    continue
                seen.add(key)
                records.append(
                    {
                        **common,
                        "name": display_name,
                        "name_norm": name_norm,
                        "is_alias": is_alias,
                    }
                )
    return records


def run(
    db_path: str | Path,
    *,
    fetch: _Fetch | None = None,
    fetched_at: str | None = None,
    actor: str = "un_sanctions_adapter",
) -> dict:
    """在 db_path 重建 UN 行，返回 parsed 和 inserted 计数。

    fetch 与 fetch_xml 同约；fetched_at 为来源抓取时间，省略则使用当前 UTC。
    actor 保留供调用方标识任务。抓取、解析、读文件或数据库失败时抛异常，不提交部分名单。
    """
    records = parse_list(fetch_xml(fetch=fetch))
    timestamp = datetime.now(timezone.utc).isoformat() if fetched_at is None else fetched_at
    schema_sql = _SCHEMA.read_text(encoding="utf-8")

    with closing(sqlite3.connect(db_path)) as conn:
        conn.executescript(schema_sql)
        # 删除和插入共享事务，读者不会因写入中断而看到半份名单。
        with conn:
            conn.execute("DELETE FROM sanctions_name WHERE source = ?", ("UN",))
            cursor = conn.executemany(
                _INSERT, ({**record, "fetched_at": timestamp} for record in records)
            )
            inserted = cursor.rowcount
    return {"parsed": len(records), "inserted": inserted}


def main(argv: list[str]) -> int:
    """接收不含程序名的参数，成功打印 JSON 并返回 0；参数错误由 argparse 退出，运行错误向上传递。"""
    parser = argparse.ArgumentParser(description="重建 UN 安理会综合制裁名单名称库")
    parser.add_argument("--db", required=True, help="SQLite 数据库路径")
    args = parser.parse_args(argv)
    print(json.dumps(run(args.db), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
