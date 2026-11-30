"""Where the UI and the demo night live: next to the package in a git
checkout, or under <prefix>/share/peel when installed with pipx or uvx."""

from __future__ import annotations

import sys
import sysconfig
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def find(rel: str) -> Path:
    """The repository copy if there is one, else the installed data file."""
    local = REPO / rel
    if local.exists():
        return local
    for base in {sysconfig.get_path("data"), sys.prefix}:
        p = Path(base) / "share" / "peel" / rel
        if p.exists():
            return p
    return local
