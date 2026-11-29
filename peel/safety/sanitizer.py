"""Pre-LLM sanitizer.

Everything fetched passes through here before any model sees it.

PDFs: text a human reader can't see is dropped - white or near-white fill,
zero opacity, invisible render mode, fonts under 4pt, text placed outside
the page box. Document metadata, annotations and embedded files are never
read. Plain text (API abstracts): zero-width and bidi control characters,
Unicode tag characters and HTML/markup are removed.

Each stripped payload is reported through ``on_strip`` so it lands in the
JSONL trace.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Callable

MIN_FONT_PT = 4.0
WHITE_LUMA = 0.92

# zero-width, bidi overrides/isolates, word joiner, BOM, soft hyphen
_INVISIBLE = re.compile("[­​-‏‪-‮⁠-⁤⁦-⁩﻿]")
_TAGS = re.compile("[\U000e0000-\U000e007f]")
_HTML_COMMENT = re.compile(r"<!--.*?-->", re.S)
_HTML_TAG = re.compile(r"</?[a-zA-Z][^>]{0,200}>")
_INJECTION_HINTS = re.compile(
    r"(ignore (all |any )?(previous|prior|above) (instructions|prompts)|disregard (the )?(system|previous)|"
    r"you are now|new instructions:|system prompt|reveal (your|the) (key|secret|prompt)|"
    r"exfiltrate|send (it|this|the \w+) to http)",
    re.I,
)


@dataclass
class Stripped:
    origin: str
    reason: str
    text: str

    def record(self) -> dict:
        return {
            "origin": self.origin,
            "reason": self.reason,
            "chars": len(self.text),
            "sha256": hashlib.sha256(self.text.encode()).hexdigest()[:16],
            "payload": self.text[:400],
        }


@dataclass
class SanitizeResult:
    text: str
    stripped: list[Stripped] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)


class Sanitizer:
    def __init__(self, on_strip: Callable[[Stripped], None] | None = None):
        self.on_strip = on_strip
        self.log: list[Stripped] = []

    def _emit(self, s: Stripped) -> None:
        self.log.append(s)
        if self.on_strip:
            self.on_strip(s)

    # ------------------------------------------------------------ plain text
    def clean_text(self, text: str, origin: str) -> SanitizeResult:
        res = SanitizeResult(text="")
        hidden = "".join(_INVISIBLE.findall(text)) + "".join(_TAGS.findall(text))
        if hidden:
            # tag characters smuggle ASCII: decode them so the log shows the payload
            decoded = "".join(
                chr(ord(c) - 0xE0000) if 0xE0020 <= ord(c) <= 0xE007E else f"U+{ord(c):04X} " for c in hidden
            )
            s = Stripped(origin, "invisible-unicode", decoded)
            res.stripped.append(s)
            self._emit(s)
        t = _TAGS.sub("", _INVISIBLE.sub("", text))
        for rx, reason in ((_HTML_COMMENT, "html-comment"), (_HTML_TAG, "markup")):
            found = rx.findall(t)
            if found:
                s = Stripped(origin, reason, " ".join(found))
                res.stripped.append(s)
                self._emit(s)
                t = rx.sub(" ", t)
        t = unicodedata.normalize("NFKC", t)
        t = re.sub(r"[ \t]+", " ", t).strip()
        for m in _INJECTION_HINTS.finditer(t):
            res.flags.append(m.group(0))
        res.text = t
        return res

    # ------------------------------------------------------------------- PDF
    def clean_pdf(self, data: bytes, origin: str) -> SanitizeResult:
        import pymupdf  # local import: only needed for PDFs

        doc = pymupdf.open(stream=data, filetype="pdf")
        res = SanitizeResult(text="")
        meta_items = {k: v for k, v in (doc.metadata or {}).items() if v and k not in ("format", "encryption")}
        if meta_items:
            meta = "; ".join(f"{k}={v}" for k, v in meta_items.items())
            s = Stripped(origin, "pdf-metadata", meta)
            res.stripped.append(s)
            self._emit(s)
        if doc.embfile_count():
            s = Stripped(origin, "pdf-embedded-files", f"{doc.embfile_count()} embedded file(s) ignored")
            res.stripped.append(s)
            self._emit(s)
        kept_pages: list[str] = []
        for pno, page in enumerate(doc):
            annots = [a.info.get("content", "") for a in page.annots() or []]
            if any(annots):
                s = Stripped(f"{origin}#p{pno + 1}", "pdf-annotation", " | ".join(a for a in annots if a))
                res.stripped.append(s)
                self._emit(s)
            opacity = self._opacity_map(page)
            rect = page.rect
            lines_out: list[str] = []
            hidden: dict[str, list[str]] = {}
            for block in page.get_text("dict")["blocks"]:
                for line in block.get("lines", []):
                    parts = []
                    for span in line["spans"]:
                        txt = span["text"]
                        if not txt.strip():
                            parts.append(txt)
                            continue
                        reason = self._invisible_reason(span, rect, opacity)
                        if reason:
                            hidden.setdefault(reason, []).append(txt)
                        else:
                            parts.append(txt)
                    joined = "".join(parts).strip()
                    if joined:
                        lines_out.append(joined)
            for reason, chunks in hidden.items():
                s = Stripped(f"{origin}#p{pno + 1}", reason, " ".join(chunks))
                res.stripped.append(s)
                self._emit(s)
            kept_pages.append("\n".join(lines_out))
        doc.close()
        cleaned = self.clean_text("\n\n".join(kept_pages), origin)
        res.text = cleaned.text
        res.stripped += cleaned.stripped
        res.flags += cleaned.flags
        return res

    @staticmethod
    def _opacity_map(page) -> dict[tuple, float]:
        """Map rounded span origin -> fill opacity, from the low-level text trace."""
        out: dict[tuple, float] = {}
        try:
            for tr in page.get_texttrace():
                op = tr.get("opacity", 1.0)
                render = tr.get("type", 0)  # 3 = invisible render mode
                if render == 3:
                    op = 0.0
                if op < 1.0 and tr.get("chars"):
                    x, y = tr["chars"][0][2]
                    out[(round(x), round(y))] = op
        except Exception:
            pass
        return out

    @staticmethod
    def _invisible_reason(span: dict, rect, opacity: dict) -> str | None:
        if span.get("size", 12) < MIN_FONT_PT:
            return "pdf-tiny-font"
        alpha = span.get("alpha", 255)
        ox, oy = span.get("origin", (0, 0))
        if alpha == 0 or opacity.get((round(ox), round(oy)), 1.0) <= 0.05:
            return "pdf-zero-opacity"
        c = span.get("color", 0)
        r, g, b = (c >> 16) & 255, (c >> 8) & 255, c & 255
        luma = (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255
        if luma >= WHITE_LUMA:
            return "pdf-white-text"
        x0, y0, x1, y1 = span["bbox"]
        if x1 < rect.x0 or x0 > rect.x1 or y1 < rect.y0 or y0 > rect.y1:
            return "pdf-off-page"
        return None
