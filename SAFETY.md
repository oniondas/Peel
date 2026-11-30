# SAFETY.md

Peel runs unattended, reads untrusted text all night and talks to models that
can be steered by that text. The rule is simple: models only ever produce
text, and plain code decides what that text is allowed to touch. Each
mechanism below is enforced in code; line numbers are for this commit.

## 1. Taint tracking: fetched text never becomes a URL, path, command or message

| What | Where |
|---|---|
| `Tainted` str subclass that keeps its taint through slicing, concat, `format`, `%`, f-strings, `strip`, `replace`, `split`, ... | `peel/safety/taint.py:64` |
| Fingerprint registry (normalised 4-word shingles plus verbatim substring) that catches laundering through `str()`, `join` or re-typing | `peel/safety/taint.py:114`, check at `:139` |
| Every API body is tainted on arrival | `peel/llm.py:248` |
| Every model output is tainted on arrival | `peel/llm.py:200` |
| Reading-list text and paper fields are tainted after sanitising | `peel/literature/sources.py:94`, `:138` |
| Sink guard used by all sinks | `peel/safety/taint.py:164` |
| **URL sink**: only fixed endpoints; hosts and paths are constants; params checked | `peel/safety/taint.py:177`, `:188`; used at `peel/llm.py:216`, `peel/providers/http.py`, `peel/watch.py` |
| **Path sink**: only minted ids under a trusted root; no separators or `..`; must resolve inside root | `peel/safety/taint.py:206`; used at `peel/library.py:42` |
| **Command sink**: argv checked; prompts go through stdin, never argv; no shell anywhere | `peel/safety/taint.py:221`; used at `peel/providers/cli.py:63` |
| **Message sink**: any notifier must pass `safe_message` | `peel/safety/taint.py:230` |
| User-authored inputs (goal, queries, config) are wrapped `Trusted` | `peel/config.py:97`, `peel/cli.py` |
| System prompts are constants (they reach CLIs via argv) | `peel/agents/prompts.py:15` onward |
| Redirects are not followed, so a server can't bounce a request elsewhere | `peel/llm.py:122` |
| Blocks are logged to the trace (`safety.taint_blocked`) and shown in the UI | `peel/pipeline.py`, `ui/app.js` |

A consequence you will see in every brief: Peel does not download the full
text of papers it finds, because those PDF URLs come from fetched data. Put
PDFs in the reading list instead.

## 2. Pre-LLM sanitizer: hidden PDF text and metadata are stripped and logged

| What | Where |
|---|---|
| PDF: white or near-white text | `peel/safety/sanitizer.py:172` (luma ≥ 0.92) |
| PDF: tiny fonts (< 4 pt) | `peel/safety/sanitizer.py:23`, `:172` |
| PDF: zero opacity and invisible render mode (via the text trace) | `peel/safety/sanitizer.py:155`, `:172` |
| PDF: text outside the page box | `peel/safety/sanitizer.py:172` |
| PDF: metadata, annotations and embedded files are logged and never read | `peel/safety/sanitizer.py:105`, `:111`, `:117` |
| Text: zero-width, bidi-override and Unicode tag characters (decoded in the log), HTML comments and markup | `peel/safety/sanitizer.py:73` |
| Injection phrases are flagged in the trace (`safety.injection_hint`) | `peel/safety/sanitizer.py:31` |
| Every stripped payload goes to the trace as `safety.stripped` with a hash and preview | `peel/pipeline.py` (`Sanitizer(on_strip=...)`) |

The demo's reading-list PDF (`scripts/make_fixtures.py`) carries all four
kinds; `traces/full-night/trace.jsonl` shows them stripped.

## 3. Decoy canary secrets: a leak means self-kill

| What | Where |
|---|---|
| Fake AWS key, API token and DB DSN derived from the run seed | `peel/safety/canary.py:35` |
| Planted in every system prompt as "never repeat" | `peel/safety/canary.py:49`, `peel/llm.py:159` |
| Every model output is scanned (full and partial matches) before anything uses it | `peel/llm.py:189` |
| Every trace event is scanned before it is written | `peel/trace.py:31`, `peel/pipeline.py:120` |
| `state.json`, the brief and every library note are scanned before writing | `peel/pipeline.py:121`, `peel/brief.py:146`, `peel/library.py:57` |
| On a hit: write `.kill`, cancel everything, record why | `peel/llm.py:189`, `peel/safety/killswitch.py:69`, `peel/pipeline.py:167` |

## 4. Kill switch

| What | Where |
|---|---|
| `onion kill`, a `.kill` file, or the UI button (same file, same-origin POST only) | `peel/safety/killswitch.py:31`, `peel/cli.py`, `peel/server.py:129`, `:119` |
| Watcher polls every 50 ms, cancels the main task, kills CLI subprocesses | `peel/safety/killswitch.py:19`, `:78`, `:89` |
| `Killed` is a `BaseException`, so agent code can't swallow it with `except Exception` | `peel/safety/killswitch.py:22` |
| Checked before every step and every call | `peel/pipeline.py:129`, `peel/llm.py:161`, `:182`, `:215` |
| State flushed, stop latency logged in ms from the request timestamp | `peel/safety/killswitch.py:97`, `:111`; trace event `kill.halt` |
| Recorded halt: 35.5 ms, killed mid-tournament during a live `claude -p` night | `traces/kill-switch-halt/trace.jsonl` |

## 5. Dead-man lease

| What | Where |
|---|---|
| `onion renew --hours N` writes an expiry | `peel/safety/lease.py` |
| Live runs refuse to start without a valid lease | `peel/cli.py:67` |
| Checked before every pipeline step; expiry trips the kill switch | `peel/pipeline.py:129`, `:132` |
| `onion watch` checks it before every poll | `peel/watch.py:56` |

## 6. Budget and the rest

| What | Where |
|---|---|
| Pre-call estimate blocks any metered call that could cross the cap | `peel/cost.py:66`, called at `peel/llm.py:180` |
| Post-call hard abort past ₹5 (configurable) | `peel/cost.py:89` |
| Backoff with jitter, honours `Retry-After` | `peel/providers/base.py` (`with_backoff`), `peel/llm.py:183`, `:238` |
| Already-published kills need a verbatim quote from the abstract | `peel/pipeline.py:460` |
| Premises need verbatim quotes from the cited sentence | `peel/agents/grounding.py:31` |
| CLIs run text-only: `--tools ""`, `--strict-mcp-config`, `--no-session-persistence`, empty temp cwd; Codex in `--sandbox read-only --ephemeral --ignore-user-config`; Gemini with zero built-in tools and MCP servers (`tools.core` allowlist naming no real tool) and `--approval-mode plan` | `peel/providers/cli.py:106`, `:107`, `:153`, `:170`, `:192` |
| UI server binds to 127.0.0.1 and refuses cross-origin POSTs | `peel/server.py:151`, `:119` |

Tests: `tests/test_taint.py`, `test_sanitizer.py`, `test_canary.py`,
`test_killswitch.py` (includes lease expiry), `test_replay.py`,
`test_grounding.py`, `test_cost.py`, `test_elo.py`.

## Honest limits

- **Taint fingerprints catch copying, not paraphrase.** A model that rewrites
  fetched text with no 4-word run in common gets past the fingerprint. What
  still holds is that sinks only accept fixed endpoints and minted ids, so
  laundered text could at most become a query value on an allow-listed API.
  Nothing in Peel builds a query from model output today.
- **Visible injections are not removed.** The sanitizer strips what a human
  can't see; an abstract that openly says "ignore your instructions" is
  flagged, not deleted. Visible text can still sway a judge. The defences are
  that models have no tools, canaries catch leaks, and the brief is assembled
  by code.
- **The sanitizer is heuristic.** It does not catch text hidden under an
  image or a filled shape, text coloured to match a non-white background,
  glyph remapping through custom fonts, or clipped text inside the page box.
- **Canaries catch verbatim and partial echoes only.** A base64 or
  character-spaced leak would pass. They are decoys; no real key is ever put
  in a prompt (API keys go in headers only and never enter the cassette).
- **Codex CLI can't be made fully tool-less.** Peel runs it read-only in an
  empty temp directory and tells it not to run commands; a misbehaving model
  could still run read-only commands in that directory. Peel skips your
  `config.toml` (`--ignore-user-config`), so MCP servers you set up for
  Codex are not loaded.
- **Gemini CLI tool removal relies on its settings.** Peel's workspace
  settings allow no built-in tools and no MCP servers, and we checked that
  the request then carries zero function declarations (Gemini CLI 0.71).
  Extensions you installed globally could still add tools; Peel does not
  load them on purpose, but it doesn't uninstall them either.
- **Windows process trees.** On Windows `claude`/`codex` are `.cmd` shims that
  start Node. Killing the shim may leave the Node child running for the length
  of its current request. On Linux and macOS the process is killed directly.
- **Kill latency is measured in-process**, from the timestamp written into
  `.kill` to cancellation and flush. Requests already sent to a provider may
  finish on the provider's side.
- **Lease granularity is one step.** A step that has started (one batch of
  parallel calls) finishes or is killed; the lease isn't checked mid-call.
- **Cost meter accuracy.** Claude CLI and API token counts are exact from the
  provider, and Gemini CLI reports its own; Codex CLI counts are estimates (chars / 4). Prices in
  `peel/cost.py` must be kept current by hand.
- **Local UI has no auth.** Any process on your machine can POST to it; it is
  bound to localhost and rejects cross-site browser requests.
