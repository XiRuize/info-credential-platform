# -*- coding: utf-8 -*-
"""Read-only HTTP API + static page server for the v4 product layer.

Default port 8788 (the v3 terminal keeps 8787). Serves:
  /                 -> 前端模块/v4/index.html
  /<file>           -> 前端模块/v4/<file>
  /data/v4/<file>   -> 数据分析模块/data/v4/<file>
  /api/v4/...       -> live read-only JSON from 数据存储模块/database v4
"""
from __future__ import annotations

import json
import mimetypes
import os
import socket
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from ..analysis import enterprise as ENTERPRISE
from ..analysis import flows as FLOWS
from ..analysis import network as NETWORK
from ..analysis import shipping as SHIPPING
from . import queries as Q
from .db import (DEFAULT_OUT_DIR, DEFAULT_WEB_DIR, db_exists, open_v4,
                 resolve_db_dir)

API_ROUTES = [
    "GET /api/v4/meta", "GET /api/v4/overview", "GET /api/v4/companies?q=&stage=&industry=&band=&province=&include_shadow=&sort=&limit=&offset=",
    "GET /api/v4/company/{company_id}", "GET /api/v4/needs?line=&min_strength=&industry=&stage=&band=&province=&q=&include_shadow=&limit=&offset=",
    "GET /api/v4/opportunities?per_line=&line=&min_strength=&industry=&stage=&band=&include_shadow=",
    "GET /api/v4/evidence/{evidence_id}", "GET /api/v4/datasets", "GET /api/v4/audit",
    "GET /api/v4/boundary", "GET /api/v4/timeline?company_id=&event_type=&limit=", "GET /api/v4/health",
    "GET /api/v4/shipping", "GET /api/v4/ports", "GET /api/v4/ports/{portid}",
    "GET /api/v4/enterprise", "GET /api/v4/enterprise/{company_id}",
    "GET /api/v4/flows", "GET /api/v4/supply-chain",
    "GET /api/v4/graph/company/{company_id}?limit=",
]

_MIME = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".geojson": "application/geo+json; charset=utf-8",
    ".svg": "image/svg+xml; charset=utf-8",
    ".png": "image/png",
    ".ico": "image/x-icon",
}


def _int(qs, key, default, lo=0, hi=1000000):
    try:
        v = int(float(qs.get(key, [str(default)])[0]))
    except Exception:
        v = default
    return max(lo, min(hi, v))


def _float(qs, key, default=0.0):
    try:
        return float(qs.get(key, [str(default)])[0])
    except Exception:
        return default


def _str(qs, key, default=""):
    return qs.get(key, [default])[0].strip()


def _bool(qs, key) -> bool:
    return _str(qs, key, "").lower() in ("1", "true", "yes", "on")


def _safe_join(base: Path, rel: str) -> Path | None:
    try:
        base_r = base.resolve()
        p = (base_r / rel.lstrip("/")).resolve()
        p.relative_to(base_r)
        return p
    except Exception:
        return None


def api_dispatch(con, path: str, qs: dict, db_dir=None):
    """Return (status, payload) for an /api/v4 request. Pure read-only."""
    if path in ("/api/v4/shipping", "/api/v4/ports"):
        return 200, SHIPPING.build_shipping_map(con)
    if path.startswith("/api/v4/ports/"):
        pid = unquote(path[len("/api/v4/ports/"):]).strip("/")
        data = SHIPPING.port_detail(con, pid)
        if data is None:
            return 404, {"error": "port not found", "portid": pid}
        return 200, data
    if path in ("/api/v4/enterprise", "/api/v4/enterprise/"):
        return 200, ENTERPRISE.build_enterprise_payload(con)
    if path.startswith("/api/v4/enterprise/"):
        cid = unquote(path[len("/api/v4/enterprise/"):]).strip("/")
        data = ENTERPRISE.company_score(con, cid)
        if data is None:
            return 404, {"error": "enterprise score not found", "company_id": cid}
        return 200, data
    if path in ("/api/v4/flows", "/api/v4/flows/"):
        return 200, FLOWS.build_flows_payload(con)
    if path in ("/api/v4/supply-chain", "/api/v4/supply-chain/"):
        return 200, NETWORK.supply_chain_payload(con)
    if path.startswith("/api/v4/graph/company/"):
        cid = unquote(path[len("/api/v4/graph/company/"):]).strip("/")
        limit = _int(qs, "limit", 12, 1, 40)
        data = NETWORK.company_graph(con, cid, limit=limit)
        if data is None:
            return 404, {"error": "company not found", "company_id": cid}
        return 200, data
    if path in ("/api/v4", "/api/v4/"):
        return 200, {"name": "出海罗盘 v4 API", "version": "4.0", "read_only": True,
                     "data_source": "数据存储模块/database v4 (compass.sqlite3 + 01..08 domain dbs)",
                     "endpoints": API_ROUTES}
    if path == "/api/v4/health":
        return 200, {"ok": True, "read_only": True, "db_dir": str(resolve_db_dir(db_dir)),
                     "counts": Q.live_counts(con)}
    if path == "/api/v4/meta":
        return 200, Q.meta_payload(con, db_dir)
    if path == "/api/v4/overview":
        return 200, {
            "generated_at": Q._now_iso(),
            **Q.overview(con),
        }
    if path == "/api/v4/companies":
        return 200, Q.list_companies(
            con, q=_str(qs, "q"), stage=_str(qs, "stage"), industry=_str(qs, "industry"),
            band=_str(qs, "band"), province=_str(qs, "province"),
            include_shadow=_bool(qs, "include_shadow"), sort=_str(qs, "sort", "stage_score"),
            limit=_int(qs, "limit", 50, 1, 500), offset=_int(qs, "offset", 0, 0, 1000000),
        )
    if path.startswith("/api/v4/company/"):
        cid = unquote(path[len("/api/v4/company/"):]).strip("/")
        data = Q.company_detail(con, cid)
        if data is None:
            return 404, {"error": "company not found", "company_id": cid}
        return 200, data
    if path == "/api/v4/needs":
        return 200, Q.list_needs(
            con, line=_str(qs, "line"), min_strength=_float(qs, "min_strength", 0),
            industry=_str(qs, "industry"), stage=_str(qs, "stage"), band=_str(qs, "band"),
            province=_str(qs, "province"), q=_str(qs, "q"),
            include_shadow=_bool(qs, "include_shadow"), sort=_str(qs, "sort", "strength"),
            limit=_int(qs, "limit", 50, 1, 500), offset=_int(qs, "offset", 0, 0, 1000000),
        )
    if path == "/api/v4/opportunities":
        return 200, Q.opportunities(
            con, per_line=_int(qs, "per_line", 12, 1, 100), line=_str(qs, "line"),
            min_strength=_float(qs, "min_strength", 0), industry=_str(qs, "industry"),
            stage=_str(qs, "stage"), band=_str(qs, "band"), q=_str(qs, "q"),
            include_shadow=_bool(qs, "include_shadow"),
        )
    if path.startswith("/api/v4/evidence/"):
        eid = unquote(path[len("/api/v4/evidence/"):]).strip("/")
        data = Q.evidence_detail(con, eid)
        if data is None:
            return 404, {"error": "evidence not found", "evidence_id": eid}
        return 200, data
    if path == "/api/v4/datasets":
        return 200, Q.datasets_payload(con)
    if path == "/api/v4/audit":
        return 200, Q.audit_payload(con, db_dir)
    if path == "/api/v4/boundary":
        return 200, Q.boundary_payload(con, db_dir)
    if path == "/api/v4/timeline":
        cid, etype = _str(qs, "company_id"), _str(qs, "event_type")
        limit = _int(qs, "limit", 100, 1, 1000)
        where, params = [], []
        if cid:
            where.append("company_id = ?")
            params.append(cid)
        if etype:
            where.append("event_type = ?")
            params.append(etype)
        w = (" WHERE " + " AND ".join(where)) if where else ""
        total = Q._scalar(con, "SELECT COUNT(*) FROM outbound_timeline" + w, params)
        items = Q._rows(
            con,
            "SELECT event_id, company_id, company_name, event_type, event_subtype, title, event_date, "
            "host_country, stage, amount_usd_low, amount_usd_high, source_url, evidence_id "
            "FROM outbound_timeline" + w + " ORDER BY COALESCE(event_date,'') DESC, event_id LIMIT ?",
            params + [limit],
        )
        return 200, {"total": total, "limit": limit, "items": items}
    return 404, {"error": "unknown endpoint", "path": path}


class Handler(BaseHTTPRequestHandler):
    server_version = "CompassV4/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args) -> None:
        if os.environ.get("COMPASS_V4_VERBOSE"):
            super().log_message(fmt, *args)

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _json(self, status: int, value) -> None:
        self._send(status, json.dumps(value, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _serve_file(self, path: Path | None) -> None:
        if path is None or not path.is_file():
            self._json(404, {"error": "not found"})
            return
        ctype = _MIME.get(path.suffix.lower()) or mimetypes.guess_type(str(path))[0] or "application/octet-stream"
        try:
            data = path.read_bytes()
        except OSError:
            self._json(404, {"error": "not readable"})
            return
        self._send(200, data, ctype)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        qs = parse_qs(parsed.query)
        web_dir: Path = self.server.web_dir  # type: ignore[attr-defined]
        data_dir: Path = self.server.data_dir  # type: ignore[attr-defined]
        db_dir = self.server.db_dir  # type: ignore[attr-defined]

        if path in ("/", "/index.html"):
            self._serve_file(web_dir / "index.html")
            return
        if path.startswith("/data/v4/"):
            self._serve_file(_safe_join(data_dir, path[len("/data/v4/"):]))
            return
        if path.startswith("/api/"):
            try:
                with open_v4(db_dir) as con:
                    status, payload = api_dispatch(con, path, qs, db_dir)
                self._json(status, payload)
            except Exception as exc:  # noqa: BLE001 - API boundary must return JSON
                self._json(500, {"error": str(exc), "type": type(exc).__name__})
            return
        # static assets under 前端模块/v4
        target = _safe_join(web_dir, path.lstrip("/"))
        if target is not None and target.is_file():
            self._serve_file(target)
            return
        self._json(404, {"error": "not found", "path": path})


def make_server(host: str = "127.0.0.1", port: int = 8788, db_dir=None,
                web_dir=None, data_dir=None) -> ThreadingHTTPServer:
    httpd = ThreadingHTTPServer((host, port), Handler)
    httpd.db_dir = resolve_db_dir(db_dir)  # type: ignore[attr-defined]
    httpd.web_dir = Path(web_dir) if web_dir else DEFAULT_WEB_DIR  # type: ignore[attr-defined]
    httpd.data_dir = Path(data_dir) if data_dir else DEFAULT_OUT_DIR  # type: ignore[attr-defined]
    return httpd


def serve(host: str = "127.0.0.1", port: int = 8788, db_dir=None, out_dir=None,
          refresh: bool = True, quiet: bool = False) -> None:
    d = resolve_db_dir(db_dir)
    if not db_exists(d):
        raise SystemExit("v4 数据库不存在：%s（请先运行 python -m 数据存储模块.warehouse.build）" % d)
    if port == 8787 and not quiet:
        print("提示：8787 是 v3 旧终端默认端口；v4 建议使用 8788。", file=sys.stderr)
    out = Path(out_dir) if out_dir else DEFAULT_OUT_DIR
    snap = out / "snapshot.json"
    if refresh or not snap.exists():
        from .export import export
        export(out_dir=out, db_dir=d, quiet=True)
        if not quiet:
            print("已从 v4 库重新生成快照：" + str(snap))
    if not (DEFAULT_WEB_DIR / "index.html").exists() and not quiet:
        print("警告：未找到前端页面 %s" % (DEFAULT_WEB_DIR / "index.html"), file=sys.stderr)
    httpd = make_server(host, port, db_dir=d, data_dir=out)
    actual_port = httpd.server_address[1]
    if not quiet:
        print("出海罗盘 v4 产品与分析层：http://%s:%s/  （只读；Ctrl+C 停止）" % (host, actual_port))
        print("API 入口：http://%s:%s/api/v4" % (host, actual_port))
        print("数据源：%s（v4 分域多库，实时只读查询）" % d)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        httpd.server_close()