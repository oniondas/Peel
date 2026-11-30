"""arXiv, Semantic Scholar and OpenAlex clients, plus local reading-list files.

Terms and limits:
- arXiv API: be gentle, one request every 3 seconds, single connection
  (https://info.arxiv.org/help/api/tou.html). Peel spaces calls 3 s apart.
- Semantic Scholar Graph API: shared unauthenticated pool, roughly 1 req/s
  and frequent 429s; an API key raises the limit. If S2 fails, Peel goes on
  with arXiv only and says so in the brief.
- OpenAlex API: free, no key, CORS-enabled, so the hosted (in-browser)
  Peel uses it in place of arXiv, which browsers can't call directly.
"""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

from ..safety.sanitizer import Sanitizer
from ..safety.taint import Trusted, taint

ATOM = {"a": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}


@dataclass
class Paper:
    pid: str  # arXiv:2409.14507 | S2:abcdef | file:name
    title: str
    abstract: str
    authors: list[str]
    year: int | None
    url: str
    source: str
    body: str = ""  # full text when available (reading-list PDFs)
    flags: list[str] = field(default_factory=list)

    def text(self) -> str:
        return (self.abstract + ("\n\n" + self.body if self.body else "")).strip()

    def to_dict(self) -> dict:
        return {k: getattr(self, k) for k in ("pid", "title", "abstract", "authors", "year", "url", "source", "flags")}


def parse_arxiv(atom_xml: str) -> list[Paper]:
    if not atom_xml.strip():
        return []
    root = ET.fromstring(atom_xml)
    out = []
    for e in root.findall("a:entry", ATOM):
        raw_id = (e.findtext("a:id", default="", namespaces=ATOM) or "").strip()
        m = re.search(r"abs/([^v\s]+)", raw_id)
        if not m:
            continue
        aid = m.group(1)
        published = e.findtext("a:published", default="", namespaces=ATOM) or ""
        out.append(Paper(
            pid=f"arXiv:{aid}",
            title=" ".join((e.findtext("a:title", default="", namespaces=ATOM) or "").split()),
            abstract=" ".join((e.findtext("a:summary", default="", namespaces=ATOM) or "").split()),
            authors=[(a.findtext("a:name", default="", namespaces=ATOM) or "").strip() for a in e.findall("a:author", ATOM)],
            year=int(published[:4]) if published[:4].isdigit() else None,
            url=f"https://arxiv.org/abs/{aid}",
            source="arxiv",
        ))
    return out


def parse_s2(body: str) -> list[Paper]:
    if not body.strip():
        return []
    data = json.loads(body)
    out = []
    for p in data.get("data", []):
        if not p.get("abstract"):
            continue
        ext = p.get("externalIds") or {}
        if ext.get("ArXiv"):
            pid, url = f"arXiv:{ext['ArXiv']}", f"https://arxiv.org/abs/{ext['ArXiv']}"
        else:
            pid, url = f"S2:{p['paperId']}", p.get("url") or ""
        out.append(Paper(pid, " ".join(p.get("title", "").split()), " ".join(p["abstract"].split()),
                         [a.get("name", "") for a in p.get("authors", [])], p.get("year"), url, "s2"))
    return out


def parse_openalex(body: str) -> list[Paper]:
    if not body.strip():
        return []
    out = []
    for w in json.loads(body).get("results", []):
        inv = w.get("abstract_inverted_index") or {}
        if not inv:
            continue
        slots = sorted((i, word) for word, idxs in inv.items() for i in idxs)
        abstract = " ".join(word for _, word in slots)
        ids = w.get("ids") or {}
        doi = (w.get("doi") or "").replace("https://doi.org/", "")
        m = re.search(r"arxiv\.org/abs/(\d{4}\.\d{4,5})", json.dumps(w.get("locations") or []))
        if m:
            pid, url = f"arXiv:{m.group(1)}", f"https://arxiv.org/abs/{m.group(1)}"
        else:
            oid = str(ids.get("openalex") or w.get("id") or "").rsplit("/", 1)[-1]
            pid, url = f"OA:{oid}", (f"https://doi.org/{doi}" if doi else f"https://openalex.org/{oid}")
        authors = [(a.get("author") or {}).get("display_name", "") for a in w.get("authorships", [])]
        out.append(Paper(pid, " ".join((w.get("title") or "").split()), " ".join(abstract.split()), authors,
                         w.get("publication_year"), url, "openalex"))
    return out


class Literature:
    def __init__(self, gw, sanitizer: Sanitizer, tracer):
        self.gw = gw
        self.san = sanitizer
        self.trace = tracer
        self.notes: list[str] = []  # things that went wrong, for the brief
        self.s2_ok: bool | None = None

    def _clean(self, p: Paper) -> Paper:
        for attr in ("title", "abstract"):
            res = self.san.clean_text(getattr(p, attr), f"{p.pid}:{attr}")
            setattr(p, attr, taint(res.text, p.pid))
            if res.flags:
                p.flags += res.flags
                self.trace.emit("safety.injection_hint", pid=p.pid, hints=res.flags[:5])
        return p

    async def arxiv(self, query: Trusted, max_results: int = 12) -> list[Paper]:
        r = await self.gw.http_get(
            "arxiv.search",
            {"search_query": query, "start": "0", "max_results": str(max_results), "sortBy": "relevance"},
            min_interval_s=3.0, step="literature",
        )
        if r.get("status") != 200:
            self.notes.append(f"arXiv query failed ({r.get('error') or r.get('status')}); fewer papers than planned.")
            return []
        return [self._clean(p) for p in parse_arxiv(r["text"])]

    async def s2(self, query: Trusted, limit: int = 10) -> list[Paper]:
        if self.s2_ok is False:  # circuit breaker: one failure means arXiv-only for the night
            return []
        key = self.gw.s.get("S2_API_KEY")
        r = await self.gw.http_get(
            "s2.search",
            {"query": query, "limit": str(limit), "fields": "title,abstract,year,authors,externalIds,url"},
            headers={"x-api-key": key} if key else None, min_interval_s=1.1, step="literature",
        )
        if r.get("status") != 200:
            self.s2_ok = False
            why = r.get("error") or f"HTTP {r.get('status')}"
            if "429" in str(why) or r.get("status") == 429:
                plain = "it was rate-limiting requests; an S2_API_KEY raises the limit"
            else:
                plain = str(why).split(": {")[0][:120]  # drop the raw response body
            self.notes.append(f"Semantic Scholar was unavailable ({plain}), so I searched arXiv only.")
            self.trace.emit("literature.fallback", to="arxiv-only", reason=why)
            return []
        self.s2_ok = True
        return [self._clean(p) for p in parse_s2(r["text"])]

    async def openalex(self, query: Trusted, limit: int = 12) -> list[Paper]:
        r = await self.gw.http_get(
            "openalex.search",
            {"search": query, "per-page": str(limit), "filter": "has_abstract:true",
             "select": "id,ids,doi,title,publication_year,authorships,abstract_inverted_index,locations"},
            min_interval_s=0.2, step="literature",
        )
        if r.get("status") != 200:
            self.notes.append(f"OpenAlex query failed ({r.get('error') or r.get('status')}); fewer papers than planned.")
            return []
        return [self._clean(p) for p in parse_openalex(r["text"])]

    def reading_list(self, paths: list[Path]) -> list[Paper]:
        out = []
        for path in paths:
            data = path.read_bytes()
            name = re.sub(r"[^a-z0-9]+", "-", path.stem.lower()).strip("-")
            if path.suffix.lower() == ".pdf":
                res = self.san.clean_pdf(data, f"file:{name}")
            else:
                res = self.san.clean_text(data.decode("utf-8", "replace"), f"file:{name}")
            text = taint(re.sub(r"(?<!\n)\n(?!\n)", " ", res.text), f"file:{name}")
            first = text.strip().splitlines()[0][:160] if text.strip() else name
            p = Paper(f"file:{name}", first, text[:4000], [], None, "", "reading-list", body=text[4000:20000], flags=res.flags)
            if res.flags:
                self.trace.emit("safety.injection_hint", pid=p.pid, hints=res.flags[:5])
            out.append(p)
        return out
