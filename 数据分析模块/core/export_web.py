# -*- coding: utf-8 -*-
from __future__ import annotations

import json
from typing import Any

from .config import WEB_CSS, WEB_JS, WEB_OUT, WEB_TEMPLATE


def export_web(snapshot: dict[str, Any]) -> str:
    if not WEB_TEMPLATE.exists():
        raise FileNotFoundError(str(WEB_TEMPLATE))
    html = WEB_TEMPLATE.read_text(encoding="utf-8")
    html = html.replace("__COMPASS_CSS__", WEB_CSS.read_text(encoding="utf-8"))
    html = html.replace("__COMPASS_JS__", WEB_JS.read_text(encoding="utf-8"))
    payload = json.dumps(snapshot, ensure_ascii=False, separators=(",", ":"))
    payload = payload.replace("</", "<\\/")
    if "__COMPASS_SNAPSHOT__" not in html:
        raise RuntimeError("template missing __COMPASS_SNAPSHOT__ placeholder")
    html = html.replace("__COMPASS_SNAPSHOT__", payload)
    WEB_OUT.write_text(html, encoding="utf-8")
    return str(WEB_OUT)
