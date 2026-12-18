# -*- coding: utf-8 -*-
"""断点状态、并发锁与运行日志。

- 状态：``数据存储模块/cache/state/<source>.json``（游标、最后成功时间、已抓 ID、失败队列）；
- 锁：``数据存储模块/cache/.locks/<source>.lock``（O_CREAT|O_EXCL 原子创建，进程退出自动清理；
  超过 ``stale_after`` 秒视为僵尸锁并接管，避免一次崩溃永久堵死）；
- 日志：``数据存储模块/cache/logs/<source>_<date>.log``（追加写，人读排查用）。
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

from .httpc import now_iso
from .spec import LOG_DIR, LOCK_DIR, STATE_DIR, lock_path, state_path

DEFAULT_STALE_AFTER = 6 * 3600


def load_state(source_id: str) -> dict[str, Any]:
    path = state_path(source_id)
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except (OSError, json.JSONDecodeError):
            pass
    return {"source_id": source_id, "cursor": None, "last_run_at": None,
            "last_success_at": None, "last_status": "never", "last_rows_new": 0,
            "rows_total": 0, "seen_ids": [], "failures": [], "runs": []}


def save_state(state: dict[str, Any]) -> None:
    source_id = state["source_id"]
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    path = state_path(source_id)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def remember(state: dict[str, Any], ids: list[str], cap: int = 200_000) -> None:
    """已抓 ID 集合：去重后保留最近 cap 个（超限丢最旧；records.jsonl 仍是权威去重源）。"""
    seen = list(state.get("seen_ids") or [])
    merged = list(dict.fromkeys([*seen, *(str(i) for i in ids)]))
    state["seen_ids"] = merged[-cap:]


class LockBusy(RuntimeError):
    pass


class FileLock:
    """同一源同一时刻只允许一个进程写入。"""

    def __init__(self, source_id: str, stale_after: int = DEFAULT_STALE_AFTER):
        self.source_id = source_id
        self.path: Path = lock_path(source_id)
        self.stale_after = stale_after
        self._fd: int | None = None

    def __enter__(self) -> "FileLock":
        LOCK_DIR.mkdir(parents=True, exist_ok=True)
        for _ in range(2):
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, json.dumps({"pid": os.getpid(), "at": now_iso()}).encode("utf-8"))
                self._fd = fd
                return self
            except FileExistsError:
                if self._stale():
                    try:
                        self.path.unlink()
                    except OSError:
                        pass
                    continue
                raise LockBusy(f"{self.source_id} 正在被另一个进程写入（锁：{self.path}）") from None
        raise LockBusy(f"{self.source_id} 锁竞争失败：{self.path}")

    def _stale(self) -> bool:
        try:
            return (time.time() - self.path.stat().st_mtime) > self.stale_after
        except OSError:
            return False

    def __exit__(self, *exc: Any) -> None:
        if self._fd is not None:
            try:
                os.close(self._fd)
            except OSError:
                pass
            self._fd = None
        try:
            self.path.unlink()
        except OSError:
            pass


def log_path(source_id: str, date: str | None = None) -> Path:
    day = date or now_iso()[:10]
    return LOG_DIR / f"{source_id}_{day}.log"


def log(source_id: str, message: str, *, echo: bool = False, date: str | None = None) -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    line = f"{now_iso()} {message}"
    with log_path(source_id, date).open("a", encoding="utf-8", newline="\n") as f:
        f.write(line + "\n")
    if echo:
        print(f"[{source_id}] {message}", flush=True)