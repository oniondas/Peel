"""SQLite response cache for live runs (same key scheme as the cassette).

A re-run of the same night after a crash, or a second goal that shares
calls with the first, costs nothing for the calls already made.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path


class ResponseCache:
    def __init__(self, path: Path | None):
        self._lock = threading.Lock()
        self.db = None
        self.hits = 0
        if path is None:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.execute(
            "create table if not exists responses (key text primary key, kind text, response text, created real)"
        )
        self.db.commit()

    def get(self, key: str) -> dict | None:
        if not self.db:
            return None
        with self._lock:
            row = self.db.execute("select response from responses where key=?", (key,)).fetchone()
        if row:
            self.hits += 1
            return json.loads(row[0])
        return None

    def put(self, key: str, kind: str, response: dict) -> None:
        if not self.db:
            return
        with self._lock:
            self.db.execute(
                "insert or replace into responses values (?,?,?,?)", (key, kind, json.dumps(response), time.time())
            )
            self.db.commit()

    def close(self) -> None:
        if self.db:
            self.db.close()
            self.db = None
