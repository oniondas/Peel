"""JSONL trace of every step. The UI tails this file over SSE."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any, Callable


class Tracer:
    def __init__(self, path: Path | None, run_id: str, scan: Callable[[str, str], None] | None = None):
        self.path = path
        self.run_id = run_id
        self.seq = 0
        self.events: list[dict] = []
        self._lock = threading.Lock()
        self._fh = None
        self.scan = scan  # canary scan hook
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
            self._fh = open(path, "a", encoding="utf-8")

    def emit(self, kind: str, **data: Any) -> dict:
        with self._lock:
            self.seq += 1
            ev = {"seq": self.seq, "t": round(time.time(), 3), "run": self.run_id, "kind": kind, **data}
            line = json.dumps(ev, ensure_ascii=False, default=str)
            if self.scan and not kind.startswith("safety."):
                self.scan(line, f"trace:{kind}")
            self.events.append(ev)
            if self._fh:
                self._fh.write(line + "\n")
                self._fh.flush()
            return ev

    def close(self) -> None:
        if self._fh:
            self._fh.flush()
            self._fh.close()
            self._fh = None
