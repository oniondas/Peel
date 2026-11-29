"""Fetch each topic's arXiv results once and freeze them to JSON.

    python -m bench.corpora            # fetch missing corpora
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import httpx

from peel.literature.sources import Paper, parse_arxiv
from .topics import TOPICS

DATA = Path(__file__).parent / "data" / "corpora"
ARXIV = "https://export.arxiv.org/api/query"
N_PAPERS = 20


def fetch(query: str, n: int = N_PAPERS) -> list[dict]:
    r = httpx.get(ARXIV, params={"search_query": query, "start": "0", "max_results": str(n), "sortBy": "relevance"}, timeout=60)
    r.raise_for_status()
    return [p.to_dict() for p in parse_arxiv(r.text) if p.abstract]


def load(slug: str) -> list[Paper]:
    rows = json.loads((DATA / f"{slug}.json").read_text())["papers"]
    return [Paper(**{k: r[k] for k in ("pid", "title", "abstract", "authors", "year", "url", "source")}) for r in rows]


def main() -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    for t in TOPICS:
        path = DATA / f"{t['slug']}.json"
        if path.exists():
            continue
        papers = fetch(t["query"])
        path.write_text(json.dumps({"topic": t, "fetched": time.strftime("%Y-%m-%d"), "papers": papers}, indent=1))
        print(t["slug"], len(papers))
        time.sleep(3.5)  # arXiv asks for one request every 3 s


if __name__ == "__main__":
    main()
