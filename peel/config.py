"""Settings, loaded from the environment and an optional .env file.

Values that come from the user (goal, queries, paths) are wrapped in
``Trusted`` so the taint checker can tell them apart from fetched text.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from .safety.taint import Trusted

STRONG_ROLES = frozenset({"reflect", "debate", "metareview", "already_done"})
CHEAP_ROLES = frozenset({"generate", "evolve", "killtest"})
ALL_ROLES = STRONG_ROLES | CHEAP_ROLES


# Accepted spellings for API keys, matched case-insensitively. Hosted
# environments often store keys under their own names (Claude_api_key,
# Openrouter_api_key); the first non-empty alias fills the canonical name.
KEY_ALIASES: dict[str, tuple[str, ...]] = {
    "ANTHROPIC_API_KEY": ("ANTHROPIC_API_KEY", "CLAUDE_API_KEY"),
    "OPENROUTER_API_KEY": ("OPENROUTER_API_KEY", "OPENROUTER_KEY"),
    "GEMINI_API_KEY": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
    "OPENAI_API_KEY": ("OPENAI_API_KEY",),
}


def resolve_key_aliases(*sources: dict[str, str]) -> dict[str, str]:
    """Canonical key name -> value, from the first source and alias that has one."""
    out: dict[str, str] = {}
    for canon, aliases in KEY_ALIASES.items():
        for src in sources:
            # exact spelling first, so OPENROUTER_API_KEY beats Openrouter_api_key
            exact = next((src[a] for a in aliases if src.get(a)), "")
            upper = {k.upper(): v for k, v in sorted(src.items()) if v}
            hit = exact or next((upper[a] for a in aliases if a in upper), "")
            if hit:
                out[canon] = hit
                break
    return out


def load_dotenv(path: Path) -> dict[str, str]:
    """Tiny .env parser: KEY=VALUE lines, # comments, no interpolation."""
    out: dict[str, str] = {}
    if not path.exists():
        return out
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip().strip('"').strip("'")
    return out


@dataclass
class Settings:
    root: Path
    provider: str = "replay"
    strong_provider: str = ""
    cassette: Path = Path("cassettes/demo.jsonl")
    embedder: str = "hash"
    budget_inr: float = 5.0
    usd_inr: float = 88.0
    env: dict[str, str] = field(default_factory=dict)

    # derived paths
    @property
    def state_dir(self) -> Path:
        return self.root / ".peel"

    @property
    def runs_dir(self) -> Path:
        return self.root / "runs"

    @property
    def library_dir(self) -> Path:
        return self.root / "library"

    @property
    def kill_file(self) -> Path:
        return self.root / ".kill"

    @property
    def lease_file(self) -> Path:
        return self.state_dir / "lease.json"

    @property
    def cache_db(self) -> Path:
        return self.state_dir / "cache.sqlite"

    @property
    def vetoes_file(self) -> Path:
        return self.state_dir / "vetoes.jsonl"

    def get(self, key: str, default: str = "") -> str:
        return self.env.get(key, default)

    def provider_for(self, role: str) -> str:
        if self.provider == "orchestrate":
            gen = self.get("ONION_ORCH_GENERATOR", "claude-cli")
            judge = self.get("ONION_ORCH_JUDGE", "codex-cli")
            return judge if role in STRONG_ROLES else gen
        if role in STRONG_ROLES and self.strong_provider:
            return self.strong_provider
        return self.provider

    @classmethod
    def load(cls, root: Path | str = ".", overrides: dict[str, str] | None = None) -> "Settings":
        root = Path(root).resolve()
        dotenv = load_dotenv(root / ".env")
        env = dict(dotenv)
        env.update({k: v for k, v in os.environ.items() if k.startswith(("ONION_", "OLLAMA_", "GEMINI_", "OPENROUTER_", "ANTHROPIC_API_KEY", "S2_"))})
        env.update(resolve_key_aliases(overrides or {}, dict(os.environ), dotenv))
        if overrides:
            env.update(overrides)
        s = cls(
            root=root,
            provider=env.get("ONION_PROVIDER", "replay") or "replay",
            strong_provider=env.get("ONION_STRONG_PROVIDER", ""),
            cassette=root / Trusted(env.get("ONION_CASSETTE", "cassettes/demo.jsonl")),
            embedder=env.get("ONION_EMBEDDER", "hash") or "hash",
            budget_inr=float(env.get("ONION_BUDGET_INR", "5") or 5),
            usd_inr=float(env.get("ONION_USD_INR", "88") or 88),
            env=env,
        )
        return s
