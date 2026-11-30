"""Dead-man lease.

Unattended work only continues while a human keeps renewing the lease
(``onion renew --hours 12``). The pipeline checks it before every step
and the watcher before every cycle; an expired or missing lease halts.
"""

from __future__ import annotations

import json
import time
from pathlib import Path


class LeaseExpired(RuntimeError):
    pass


def renew(lease_file: Path, hours: float, by: str = "cli") -> dict:
    lease_file.parent.mkdir(parents=True, exist_ok=True)
    now = time.time()
    data = {"renewed_at": now, "expires_at": now + hours * 3600, "by": by, "hours": hours}
    lease_file.write_text(json.dumps(data), encoding="utf-8")
    return data


def status(lease_file: Path, now: float | None = None) -> dict:
    now = time.time() if now is None else now
    if not lease_file.exists():
        return {"valid": False, "reason": "no lease; run `onion renew`", "remaining_s": 0}
    data = json.loads(lease_file.read_text(encoding="utf-8"))
    remaining = data["expires_at"] - now
    return {
        "valid": remaining > 0,
        "reason": "ok" if remaining > 0 else "lease expired; run `onion renew`",
        "remaining_s": max(0, round(remaining)),
        "expires_at": data["expires_at"],
    }


def require(lease_file: Path) -> None:
    st = status(lease_file)
    if not st["valid"]:
        raise LeaseExpired(st["reason"])
