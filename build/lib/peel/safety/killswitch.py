"""Kill switch.

Three ways to pull it: ``onion kill``, creating a ``.kill`` file, or the
UI button (which writes the same file through the local server). The
running pipeline watches the file every 50 ms, cancels every in-flight
task (HTTP calls and CLI subprocesses included), flushes state, and logs
the stop latency in milliseconds measured from the moment the kill was
requested (the timestamp written into the file).
"""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Callable

POLL_S = 0.05


class Killed(BaseException):
    """Raised inside the pipeline when the switch is pulled. BaseException
    so a broad ``except Exception`` in agent code can't swallow it."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def request_kill(kill_file: Path, reason: str = "user", by: str = "cli") -> dict:
    payload = {"requested_at_ns": time.time_ns(), "reason": reason, "by": by}
    kill_file.write_text(json.dumps(payload), encoding="utf-8")
    return payload


def read_kill(kill_file: Path) -> dict | None:
    if not kill_file.exists():
        return None
    try:
        data = json.loads(kill_file.read_text(encoding="utf-8") or "{}")
    except (json.JSONDecodeError, OSError):
        data = {}
    if "requested_at_ns" not in data:
        data["requested_at_ns"] = int(kill_file.stat().st_mtime_ns)
        data.setdefault("reason", "kill file present")
        data.setdefault("by", "file")
    return data


class KillSwitch:
    def __init__(self, kill_file: Path, on_halt: Callable[[dict], None] | None = None):
        self.kill_file = kill_file
        self.on_halt = on_halt
        self.tripped: dict | None = None
        self._main: asyncio.Task | None = None
        self._watcher: asyncio.Task | None = None
        self.procs: set[asyncio.subprocess.Process] = set()

    def check(self) -> None:
        """Synchronous check used between steps."""
        if self.tripped:
            raise Killed(self.tripped.get("reason", "killed"))
        k = read_kill(self.kill_file)
        if k:
            self.tripped = k
            raise Killed(k.get("reason", "killed"))

    def trip(self, reason: str, by: str = "internal") -> None:
        """Pull the switch from inside (canary, lease expiry, budget)."""
        if not self.kill_file.exists():
            request_kill(self.kill_file, reason, by)
        self.tripped = read_kill(self.kill_file)
        if self._main and not self._main.done():
            self._kill_procs()
            self._main.cancel()

    async def _watch(self) -> None:
        while True:
            k = read_kill(self.kill_file)
            if k:
                self.tripped = k
                self._kill_procs()
                if self._main and not self._main.done():
                    self._main.cancel()
                return
            await asyncio.sleep(POLL_S)

    def _kill_procs(self) -> None:
        for p in list(self.procs):
            if p.returncode is None:
                try:
                    p.kill()
                except ProcessLookupError:
                    pass

    async def run(self, coro, flush: Callable[[], None]):
        """Run the pipeline coroutine under the switch."""
        self._main = asyncio.ensure_future(coro)
        self._watcher = asyncio.ensure_future(self._watch())
        try:
            return await self._main
        except (asyncio.CancelledError, Killed):
            if not self.tripped:
                raise
            self._kill_procs()
            flush()
            stopped_ns = time.time_ns()
            info = dict(self.tripped)
            info["stopped_at_ns"] = stopped_ns
            info["stop_latency_ms"] = round((stopped_ns - info["requested_at_ns"]) / 1e6, 1)
            if self.on_halt:
                self.on_halt(info)
            raise Killed(info.get("reason", "killed")) from None
        finally:
            if self._watcher and not self._watcher.done():
                self._watcher.cancel()

    @staticmethod
    def clear(kill_file: Path) -> None:
        if kill_file.exists():
            kill_file.unlink()
