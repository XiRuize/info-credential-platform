# -*- coding: utf-8 -*-
"""Zero-dependency read-only HTTP API + static product server."""
from __future__ import annotations

import json
import mimetypes
import sqlite3
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

from .config import AS_OF, DB_PATH, WEB_OUT
from .db import connect, counts
from .evidence import EvidenceWriter
from .query import (
    contacts_payload,
    ecosystem_payload,
    evidence_payload,
    get_entity,
    list_entities,
    list_signals,
    list_tenders,
    list_wealth,
    overview,
    research_payload,
    search_all,
    tender_facets,
    tools_payload,
    wealth_summary,
)

API_INDEX = {
    "name": "出海罗盘 API",
    "version": "3.0.0",
    "read_only": True,
    "endpoints": [
        "GET /api/health", "GET /api/overview", "GET /api/signals",
        "GET /api/entities", "GET /api/entities/{id}", "GET /api/tenders",
        "GET /api/tenders/facets", "GET /api/wealth", "GET /api/wealth/summary",
        "GET /api/contacts", "GET /api/ecosystem", "GET /api/research",
        "GET /api/tools", "GET /api/evidence", "GET /api/verify",
        "GET /api/search?q=", "GET /api/meta",
        "GET /api/announcements?q=&action=&country=&stage=", "GET /api/sources",
        "GET /api/progress", "GET /api/demand", "GET /api/risk", "GET /api/mdb",
        "GET /api/opportunities?per_bank=", "GET /api/trace?signal=&entity=",
    ],
}


def _int(qs: dict[str, list[str]], key: str, default: int, maximum: int = 500) -> int:
    try:
        v = int(qs.get(key, [str(default)])[0])
    except Exception:
        v = default
    return max(0, min(maximum, v))


def _str(qs: dict[str, list[str]], key: str, default: str = "") -> str:
    return qs.get(key, [default])[0]


class Handler(BaseHTTPRequestHandler):
    server_version = "Compass/2.0"

    def log_message(self, fmt: str, *args) -> None:
        if "--verbose" in sys.argv:
            super().log_message(fmt, *args)

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, value) -> None:
        self._send(status, json.dumps(value, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def _conn(self) -> sqlite3.Connection:
        return connect(DB_PATH)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        qs = parse_qs(parsed.query)
        if path in ("/", "/index.html", "/compass.html"):
            if not WEB_OUT.exists():
                self._send(503, "web not built: python -m 数据分析模块.core.cli build".encode("utf-8"), "text/plain; charset=utf-8")
                return
            data = WEB_OUT.read_bytes()
            self._send(200, data, "text/html; charset=utf-8")
            return
        if path.startswith("/assets/"):
            # intentionally no mutable asset dir; keep the product single-file
            self._json(404, {"error": "not found"})
            return
        if not path.startswith("/api/"):
            self._json(404, {"error": "not found"})
            return
        conn = self._conn()
        try:
            self._api(path, qs, conn)
        except Exception as exc:  # noqa: BLE001 - API boundary should return JSON
            self._json(500, {"error": str(exc)})
        finally:
            conn.close()

    def _api(self, path: str, qs: dict[str, list[str]], conn: sqlite3.Connection) -> None:
        if path == "/api":
            self._json(200, API_INDEX)
            return
        if path == "/api/health":
            chain = EvidenceWriter(conn).verify_chain()
            self._json(200, {"ok": True, "as_of": AS_OF, "counts": counts(conn), "chain": chain})
            return
        if path == "/api/meta":
            self._json(200, {"as_of": AS_OF, "counts": counts(conn),
                             "chain": EvidenceWriter(conn).verify_chain(), "api": API_INDEX})
            return
        if path == "/api/overview":
            self._json(200, overview(conn, top_targets=_int(qs, "targets", 8, 30),
                                     latest_signals=_int(qs, "signals", 8, 50)))
            return
        if path == "/api/signals":
            limit = _int(qs, "limit", 100, 500)
            self._json(200, list_signals(conn, q=_str(qs, "q"), signal_type=_str(qs, "type"),
                                         stage=_str(qs, "stage"), country=_str(qs, "country"),
                                         confidence=_str(qs, "confidence"), order=_str(qs, "sort", "date"),
                                         limit=limit, offset=_int(qs, "offset", 0, 100000)))
            return
        if path == "/api/entities":
            self._json(200, list_entities(conn, q=_str(qs, "q"), stage=_str(qs, "stage"),
                                          country=_str(qs, "country"), limit=_int(qs, "limit", 100, 500),
                                          offset=_int(qs, "offset", 0, 100000)))
            return
        if path.startswith("/api/entities/"):
            eid = path.split("/api/entities/", 1)[1].strip("/")
            e = get_entity(conn, eid)
            self._json(200 if e else 404, e or {"error": "entity not found"})
            return
        if path == "/api/tenders":
            self._json(200, list_tenders(conn, q=_str(qs, "q"), country=_str(qs, "country"),
                                         status=_str(qs, "status"), category=_str(qs, "category"),
                                         due=_str(qs, "due"), sort=_str(qs, "sort", "importance"),
                                         limit=_int(qs, "limit", 50, 500),
                                         offset=_int(qs, "offset", 0, 1000000)))
            return
        if path == "/api/tenders/facets":
            self._json(200, tender_facets(conn))
            return
        if path == "/api/wealth":
            self._json(200, list_wealth(conn, q=_str(qs, "q"), country=_str(qs, "country"),
                                        region=_str(qs, "region"),
                                        current_only=_str(qs, "current", "1") != "0",
                                        limit=_int(qs, "limit", 100, 500),
                                        offset=_int(qs, "offset", 0, 1000000)))
            return
        if path == "/api/wealth/summary":
            self._json(200, wealth_summary(conn))
            return
        if path == "/api/contacts":
            self._json(200, contacts_payload(conn))
            return
        if path == "/api/ecosystem":
            self._json(200, ecosystem_payload(conn))
            return
        if path == "/api/research":
            self._json(200, research_payload(conn))
            return
        if path == "/api/tools":
            self._json(200, tools_payload(conn))
            return
        if path == "/api/evidence":
            self._json(200, evidence_payload(conn))
            return
        if path == "/api/verify":
            self._json(200, EvidenceWriter(conn).verify_chain())
            return
        if path == "/api/search":
            q = _str(qs, "q").strip()
            if not q:
                self._json(400, {"error": "q is required"})
                return
            self._json(200, {"q": q, **search_all(conn, q, _int(qs, "limit", 6, 20))})
            return
        # --- v3 研判引擎端点 ---
        from . import query_v3 as q3
        if path == "/api/announcements":
            self._json(200, q3.list_announcements(
                conn, q=_str(qs, "q"), action=_str(qs, "action"), country=_str(qs, "country"),
                stage=_str(qs, "stage"), via=_str(qs, "via"),
                limit=_int(qs, "limit", 60, 500), offset=_int(qs, "offset", 0, 100000)))
            return
        if path == "/api/sources":
            self._json(200, q3.source_health(conn))
            return
        if path == "/api/progress":
            self._json(200, q3.progress_overview(conn))
            return
        if path == "/api/demand":
            self._json(200, q3.demand_map(conn))
            return
        if path == "/api/risk":
            self._json(200, q3.risk_overview(conn))
            return
        if path == "/api/mdb":
            self._json(200, q3.mdb_payload(conn))
            return
        if path == "/api/opportunities":
            self._json(200, q3.opportunity_pool(conn, per_bank=_int(qs, "per_bank", 12, 50)))
            return
        if path == "/api/trace":
            from .lineage import explain_stage, trace_signal
            sid = _str(qs, "signal")
            eid = _str(qs, "entity")
            if sid:
                out = trace_signal(conn, sid)
            elif eid:
                out = explain_stage(conn, eid)
            else:
                self._json(400, {"error": "signal or entity is required"})
                return
            if not out:
                self._json(404, {"error": "not found"})
                return
            self._json(200, out)
            return
        self._json(404, {"error": "unknown endpoint"})


def serve(host: str = "127.0.0.1", port: int = 8787) -> None:
    if not DB_PATH.exists():
        raise SystemExit("database not found, run: python -m 数据分析模块.core.cli build")
    httpd = ThreadingHTTPServer((host, port), Handler)
    print("出海罗盘 API + Web: http://%s:%s" % (host, port))
    print("只读演示服务；数据截至 %s。Ctrl+C 停止。" % AS_OF)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        httpd.server_close()


if __name__ == "__main__":
    serve()
