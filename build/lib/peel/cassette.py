"""VCR cassette of raw LLM, embedding and API responses.

record: every external call's request and raw response is appended to
cassette.jsonl. replay: the same code runs, but every call is answered
from the cassette by content key (sha256 of the canonical request), so a
replay needs zero keys and zero network and reproduces the run exactly.
Identical requests are answered in the order they were recorded.
"""

from __future__ import annotations

import hashlib
import json
import threading
from collections import defaultdict, deque
from pathlib import Path
from typing import Any


class CassetteMiss(KeyError):
    def __init__(self, kind: str, key: str, request: dict):
        super().__init__(f"no recorded {kind} response for key {key[:12]}")
        self.kind = kind
        self.key = key
        self.request = request


def request_key(kind: str, request: dict) -> str:
    canon = json.dumps({"kind": kind, "request": request}, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


class Cassette:
    def __init__(self, path: Path, mode: str):
        assert mode in ("record", "replay", "off")
        self.path = path
        self.mode = mode
        self.meta: dict[str, Any] = {}
        self._entries: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()
        self.hits = 0
        self.writes = 0
        if mode == "replay":
            self._load()
        elif mode == "record":
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("", encoding="utf-8")

    def _load(self) -> None:
        if not self.path.exists():
            raise FileNotFoundError(f"cassette not found: {self.path}")
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            e = json.loads(line)
            if e.get("kind") == "meta":
                self.meta.update(e["data"])
                continue
            self._entries[e["key"]].append(e)

    def write_meta(self, **data: Any) -> None:
        if self.mode != "record":
            return
        self.meta.update(data)
        self._append({"kind": "meta", "data": data})

    def _append(self, entry: dict) -> None:
        with self._lock:
            with open(self.path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, ensure_ascii=False, sort_keys=True) + "\n")
            self.writes += 1

    def lookup(self, kind: str, request: dict) -> dict:
        key = request_key(kind, request)
        with self._lock:
            q = self._entries.get(key)
            if not q:
                raise CassetteMiss(kind, key, request)
            e = q.popleft() if len(q) > 1 else q[0]
            self.hits += 1
        return e["response"]

    def record(self, kind: str, request: dict, response: dict) -> None:
        if self.mode != "record":
            return
        self._append({"kind": kind, "key": request_key(kind, request), "request": request, "response": response})
