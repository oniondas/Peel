# AGENT.md: how Peel works

Peel runs one "night" at a time. A night takes a research goal, some arXiv
queries and an optional reading list, and ends with a morning brief, a
library entry per surviving hypothesis, a full JSONL trace and (optionally) a
replayable cassette.

## The night, step by step

```
literature ─▶ evidence pack ─▶ ┌──────────── round r ─────────────┐ ─▶ already-done ─▶ kill-tests ─▶ brief + library
                               │ generate (r=1) │ evolve (r>1)    │
                               │ ground (citation check, code)    │
                               │ proximity (dedupe + veto match)  │
                               │ reflect (3 critics)              │
                               │ tournament (Elo, pairwise judge) │
                               │ meta-review (advice for next r)  │
                               └──────────────────────────────────┘
```

| Step | Agent / code | Model role | File |
|---|---|---|---|
| Literature | arXiv + Semantic Scholar clients, reading-list loader, sanitizer | none | `peel/literature/sources.py` |
| Evidence pack | BM25 over sentences, every sentence gets a stable id | none | `peel/literature/corpus.py` |
| Generate | 3 strategies (synthesis, out-of-the-box, contrarian), vetoes and meta-review advice in the prompt | `generate` (cheap) | `peel/pipeline.py` `Night.generate` |
| Ground | each premise must cite an evidence sentence and quote it verbatim; otherwise struck | none | `peel/agents/grounding.py` |
| Proximity | embeddings; near-duplicates retired; anything close to a vetoed idea auto-struck; similarity also steers pairing | none (embedder) | `Night.admit`, `peel/embed.py` |
| Reflect | methodologist, skeptic and novelty critics score 4 dimensions independently; the spread is the disagreement map | `reflect` (strong) | `Night.reflect` |
| Rank | Swiss pairing on Elo, position randomised per match, debate mode between top-4, Elo math in code | `debate` (strong) | `Night.tournament`, `peel/agents/elo.py` |
| Meta-review | recurring flaws and winning patterns, fed to the next round | `metareview` (strong) | `Night.metareview` |
| Evolve | refine #1, re-ground #2, combine #1+#2 | `evolve` (cheap) | `Night.evolve` |
| Already done? | nearest paper by embedding, then a judge; a kill needs a verbatim quote from the abstract | `already_done` (strong) | `Night.already_done` |
| Kill-test | cheapest falsifying experiment with cost and time | `killtest` (cheap) | `Night.killtests` |
| Brief | written by code from the run's data, no model | none | `peel/brief.py` |
| Library | Markdown note per survivor + shared BibTeX | none | `peel/library.py` |

Everything deterministic (citation checks, Elo, pairing, dedupe thresholds,
safety checks, the cost meter, the brief) is plain code.

## Providers

One interface, `LLMProvider.complete(LLMRequest) -> LLMResponse`
(`peel/providers/base.py`). All calls go through `Gateway.ask`
(`peel/llm.py`), which handles routing, the cassette, the SQLite cache, the
cost meter, backoff, canary scanning, taint marking and tracing.

| `ONION_PROVIDER` | What runs | Billing |
|---|---|---|
| `replay` (default) | answers from `cassettes/*.jsonl`; zero keys, zero network | ₹0 |
| `ollama` | local model, e.g. `qwen2.5:7b-instruct` or `llama3.1:8b` | local, ₹0 |
| `gemini` | Gemini API free tier (`gemini-2.5-flash`) | free tier |
| `openrouter` | any `:free` model, or paid models (metered) | free / metered |
| `anthropic` | Messages API; best kept for the strong roles only | metered, counts against the cap |
| `claude-cli` | `claude -p` headless on your Claude subscription | subscription (shown, not capped) |
| `codex-cli` | `codex exec` headless on your ChatGPT plan (Plus, Pro, Team) | subscription |
| `gemini-cli` | `gemini` headless on your Google account (free Gemini Code Assist tier or a Google AI plan) | subscription |
| `orchestrate` | generator CLI for cheap roles, judge CLI for strong roles (`ONION_ORCH_GENERATOR`, `ONION_ORCH_JUDGE`) | subscription |

Split roles with `ONION_STRONG_PROVIDER`, for example
`ONION_FALLBACK_PROVIDER` names a provider that takes over a role for the rest of the night if its own provider fails hard (rejected key, no credit, retired model, or a rate limit that outlasts five retries). The switch is traced as `provider.fallback`, noted in the brief, and replays identically.

`ONION_PROVIDER=ollama` plus `ONION_STRONG_PROVIDER=anthropic` puts
generate/evolve/kill-test on the local model and reflect/debate/meta-review/
already-done on Claude. Strong roles are `reflect`, `debate`, `metareview`,
`already_done`; cheap roles are `generate`, `evolve`, `killtest`
(`peel/config.py`).

Embeddings (`ONION_EMBEDDER`): `hash` (no model, default), `ollama`
(`nomic-embed-text`), `fastembed` (`bge-small-en-v1.5`, `pip install .[embed]`).

### Provider terms and rate limits

- **arXiv API**: one request every 3 seconds, single connection. Peel spaces calls 3 s apart.
- **Semantic Scholar**: shared unauthenticated pool, frequent 429s; set `S2_API_KEY` for a higher limit. One failure switches the night to arXiv-only, and the brief says so.
- **Gemini free tier**: low per-minute and per-day caps; Google may use free-tier prompts to improve its products, so don't send confidential goals there.
- **OpenRouter `:free` models**: small daily caps; the upstream provider's logging policy applies.
  Accounts with no credits get about 50 free requests a day; a night uses 13-15 when only generation runs there. Free models change often, so Peel sends a fallback chain (`ONION_OPENROUTER_MODEL` accepts a comma-separated list) and turns reasoning off so answers aren't empty.
- **Anthropic API**: metered per token, rate limits by usage tier; automated use is fine under the commercial terms.
- **Claude Code / Codex CLIs**: licensed for your own use on your own subscription. Running them unattended overnight is personal automation; don't share the account or resell the output. Plans have rolling usage windows; heavy nights can hit them, and Peel backs off and records the retries in the trace.
- **Ollama**: local; the only limit is your hardware.

## Tool permissions

No model in Peel has tools. Models receive text and return text; code decides
what happens next.

| Capability | Who has it | Guard |
|---|---|---|
| Network | `Gateway.http_get` and providers only, to the fixed endpoints in `ENDPOINTS` | `safe_url` (`peel/safety/taint.py`) |
| Files written | `runs/<id>/`, `library/`, `.peel/`, cassettes | names are minted ids; `safe_path` |
| Processes | `claude`, `codex` and `gemini` CLIs only, prompt via stdin | `safe_argv`; `--tools ""`, `--strict-mcp-config`, read-only sandbox |
| Outgoing messages | none by default; `safe_message` guards any notifier you add | taint check |
| Claude CLI | text only: `--tools "" --strict-mcp-config --no-session-persistence`, empty temp cwd | `peel/providers/cli.py` |
| Codex CLI | `--sandbox read-only --ephemeral --ignore-user-config`, empty temp cwd, prompt says no commands; see SAFETY.md for the limit | `peel/providers/cli.py` |
| Gemini CLI | no built-in tools, no MCP servers, `--approval-mode plan`, Peel's system prompt replaces the agent prompt, empty temp cwd | `peel/providers/cli.py` |

## Files a run produces

```
runs/<id>/state.json    everything: hypotheses, matches, disagreement, cost, safety log
runs/<id>/trace.jsonl   one event per step, call, match, strip, block, halt; say.* events carry each agent's words for the Live floor
runs/<id>/brief.md      morning brief (brief.json for machines)
library/<date>-<run>-<hid>.md, library/peel.bib
cassettes/<run>.jsonl   when recorded: every raw LLM, embedding and HTTP response
```
