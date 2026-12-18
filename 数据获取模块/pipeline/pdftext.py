# -*- coding: utf-8 -*-
"""PDF → 文本（可选依赖 PyMuPDF）。

为什么单独一层：解析器要能离线单测（喂文本），而 PDF 解码是「环境能力」。
缺依赖时给出明确安装命令，不静默降级——扫描件/加密件也会如实标记 ``ok=False``，
绝不把「没取到文字」伪装成「公告没有内容」。

安装：``python -m pip install pymupdf``（约 20 MB，纯本地解码，无外部服务）。
"""
from __future__ import annotations

import hashlib
from typing import Any

MAX_PAGES = 60
MAX_CHARS = 200_000
MIN_CHARS = 40


class MissingPdfDependency(RuntimeError):
    pass


def _open(data: bytes) -> Any:
    try:
        import pymupdf  # noqa: PLC0415 - 可选依赖，按需导入
    except ImportError:  # pragma: no cover - 依赖缺失分支
        raise MissingPdfDependency(
            "缺少 PDF 解析依赖：python -m pip install pymupdf"
        ) from None
    return pymupdf.open(stream=data, filetype="pdf")


def extract_text(data: bytes, *, max_pages: int = MAX_PAGES,
                 max_chars: int = MAX_CHARS) -> dict[str, Any]:
    """返回 ``{text, pages, chars, ok, error, sha256}``；不抛异常（除缺依赖）。"""
    out: dict[str, Any] = {"text": "", "pages": 0, "chars": 0, "ok": False,
                           "error": "", "sha256": hashlib.sha256(data).hexdigest()}
    if not data.startswith(b"%PDF") and b"%PDF" not in data[:1024]:
        out["error"] = "不是 PDF（可能被重定向到错误页）"
        return out
    try:
        doc = _open(data)
    except MissingPdfDependency:
        raise
    except Exception as e:  # noqa: BLE001 - 损坏/加密/非标准 PDF
        out["error"] = f"{type(e).__name__}: {e}"
        return out
    try:
        if getattr(doc, "needs_pass", False):
            out["error"] = "PDF 加密，未尝试破解"
            return out
        out["pages"] = int(doc.page_count)
        chunks: list[str] = []
        total = 0
        for i, page in enumerate(doc):
            if i >= max_pages:
                break
            t = page.get_text("text") or ""
            chunks.append(t)
            total += len(t)
            if total >= max_chars:
                break
        text = "\n".join(chunks)[:max_chars]
        out["text"] = text
        out["chars"] = len(text)
        out["ok"] = out["chars"] >= MIN_CHARS
        if not out["ok"]:
            out["error"] = "无可抽取文本（扫描件/图片版，需 OCR）"
        return out
    finally:
        try:
            doc.close()
        except Exception:  # noqa: BLE001
            pass


def text_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()