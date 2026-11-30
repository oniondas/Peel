"""Taint tracking.

Rule: text that came from outside (API bodies, PDFs, LLM output) can never
become a URL, a file path, a process argument or an outgoing message.

Two layers, because Python strings are easy to launder (an f-string turns a
str subclass back into a plain str):

1. ``Tainted`` - a str subclass that keeps its taint through the common
   string operations (concat, slicing, format, strip, replace, ...).
2. ``REGISTRY`` - every tainted text is also fingerprinted (normalized word
   4-grams plus the normalized text itself). Sinks check values against the
   fingerprints, so laundering through f-strings, ``str()`` or ``"".join``
   is still caught.

Only values wrapped in ``Trusted`` (built from config / CLI input) skip the
fingerprint check. Nothing in the pipeline wraps fetched text in Trusted.
"""

from __future__ import annotations

import re
import threading
from pathlib import Path
from typing import Callable, Iterable
from urllib.parse import urlencode

_WORD = re.compile(r"[a-z0-9]+")
NGRAM = 4
MIN_SUBSTRING = 12  # chars of normalized text that count as a verbatim leak


class TaintError(RuntimeError):
    def __init__(self, sink: str, reason: str, value: str):
        super().__init__(f"taint blocked at {sink} sink: {reason}")
        self.sink = sink
        self.reason = reason
        self.preview = value[:80]


class Trusted(str):
    """User-authored value (config, CLI args, the research goal)."""

    __slots__ = ()


def _wrap(method_name: str):
    base = getattr(str, method_name)

    def inner(self, *a, **kw):
        out = base(self, *a, **kw)
        if isinstance(out, str) and not isinstance(out, Tainted):
            return Tainted(out, self.source)
        if isinstance(out, list):
            return [Tainted(x, self.source) if isinstance(x, str) else x for x in out]
        if isinstance(out, tuple):
            return tuple(Tainted(x, self.source) if isinstance(x, str) else x for x in out)
        return out

    inner.__name__ = method_name
    return inner


class Tainted(str):
    """A string whose content came from outside the trust boundary."""

    source: str

    def __new__(cls, value: str, source: str = "external"):
        obj = super().__new__(cls, value)
        obj.source = source
        return obj

    def __add__(self, other):
        return Tainted(str.__add__(self, other), self.source)

    def __radd__(self, other):
        return Tainted(str(other) + str(self), self.source)

    def __mod__(self, other):
        return Tainted(str.__mod__(self, other), self.source)

    def __rmod__(self, other):
        return Tainted(str(other) % str(self), self.source)

    def __format__(self, spec):
        return Tainted(str.__format__(self, spec), self.source)

    def __reduce__(self):
        return (Tainted, (str(self), self.source))


for _m in (
    "__getitem__", "strip", "lstrip", "rstrip", "lower", "upper", "title",
    "casefold", "replace", "split", "rsplit", "splitlines", "partition",
    "rpartition", "format", "join", "center", "ljust", "rjust", "zfill",
    "expandtabs", "translate", "removeprefix", "removesuffix", "capitalize",
    "swapcase",
):
    setattr(Tainted, _m, _wrap(_m))


def _norm(text: str) -> str:
    return " ".join(_WORD.findall(str(text).lower()))


def _grams(norm: str) -> set[int]:
    words = norm.split()
    if len(words) < NGRAM:
        return set()
    return {hash(tuple(words[i : i + NGRAM])) for i in range(len(words) - NGRAM + 1)}


class TaintRegistry:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._grams: set[int] = set()
        self._texts: list[str] = []
        self._joined = ""
        self.on_block: Callable[[TaintError], None] | None = None
        self.blocked: list[dict] = []

    def clear(self) -> None:
        with self._lock:
            self._grams.clear()
            self._texts.clear()
            self._joined = ""
            self.blocked.clear()

    def register(self, text: str, source: str = "external") -> Tainted:
        norm = _norm(text)
        with self._lock:
            self._grams |= _grams(norm)
            if norm:
                self._texts.append(norm)
                self._joined += "\n" + norm
        return text if isinstance(text, Tainted) else Tainted(text, source)

    def match(self, value: str) -> str | None:
        """Return a reason string if value carries tainted content."""
        if isinstance(value, Tainted):
            return f"value is Tainted (source={value.source})"
        if isinstance(value, Trusted):
            return None
        norm = _norm(value)
        if not norm:
            return None
        with self._lock:
            if self._grams & _grams(norm):
                return "value shares a 4-word run with fetched text"
            if len(norm) >= MIN_SUBSTRING and norm in self._joined:
                return "value appears verbatim in fetched text"
        return None


REGISTRY = TaintRegistry()


def taint(text: str, source: str) -> Tainted:
    """Mark fetched text as tainted and fingerprint it."""
    return REGISTRY.register(text, source)


def assert_untainted(value: str, sink: str) -> None:
    reason = REGISTRY.match(value)
    if reason:
        err = TaintError(sink, reason, str(value))
        REGISTRY.blocked.append({"sink": sink, "reason": reason, "preview": err.preview})
        if REGISTRY.on_block:
            REGISTRY.on_block(err)
        raise err


# --------------------------------------------------------------------- sinks
# Every place where a string leaves the process goes through one of these.

ENDPOINTS = {
    "arxiv.search": "https://export.arxiv.org/api/query",
    "s2.search": "https://api.semanticscholar.org/graph/v1/paper/search",
    "openalex.search": "https://api.openalex.org/works",
    "ollama.chat": "{OLLAMA_HOST}/api/chat",
    "ollama.embed": "{OLLAMA_HOST}/api/embed",
    "gemini.generate": "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
    "openrouter.chat": "https://openrouter.ai/api/v1/chat/completions",
    "anthropic.messages": "https://api.anthropic.com/v1/messages",
    "openai.chat": "https://api.openai.com/v1/chat/completions",
}


def safe_url(endpoint: str, *, params: dict[str, str] | None = None, fmt: dict[str, str] | None = None) -> str:
    """Build a URL from a fixed endpoint. Hosts and paths are constants;
    format slots and query parameter values must be untainted."""
    if endpoint not in ENDPOINTS:
        raise TaintError("url", f"unknown endpoint {endpoint!r}", endpoint)
    for k, v in (fmt or {}).items():
        assert_untainted(v, "url")
    for k, v in (params or {}).items():
        assert_untainted(v if isinstance(v, str) else str(v), "url")
    url = ENDPOINTS[endpoint].format(**(fmt or {}))
    if params:
        url = url + "?" + urlencode(params)
    return url


_SAFE_NAME = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,80}$")


def safe_path(root: Path, *parts: str) -> Path:
    """Join generated names under a trusted root. Names must be simple
    slugs (ids we minted) and untainted; no separators, no '..'."""
    p = Path(root)
    for part in parts:
        assert_untainted(part, "path")
        if not _SAFE_NAME.match(part) or ".." in part:
            raise TaintError("path", f"unsafe path segment {part!r}", part)
        p = p / part
    resolved = p.resolve()
    if not str(resolved).startswith(str(Path(root).resolve())):
        raise TaintError("path", "path escapes root", str(p))
    return resolved


def safe_argv(argv: Iterable[str]) -> list[str]:
    """Process arguments must be untainted. Prompts go through stdin."""
    out = []
    for a in argv:
        assert_untainted(a, "argv")
        out.append(str(a))
    return out


def safe_message(text: str) -> str:
    """Outgoing notifications (desktop toast, webhook) carry only our own
    template text, never fetched or generated content."""
    assert_untainted(text, "message")
    return str(text)
