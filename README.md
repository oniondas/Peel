# Peel

An overnight research co-scientist. Give it a research goal before bed; it
reads arXiv, proposes hypotheses, has critics tear them apart, runs an Elo
tournament of pairwise debates, evolves the winners, and leaves you a morning
brief where every factual claim quotes a real sentence from a real paper.

The design follows Google's AI co-scientist paper
([arXiv:2502.18864](https://arxiv.org/abs/2502.18864)), built small and
cheap: ₹0 of tooling, local or free models where they're good enough, a hard
₹5 nightly cap on anything metered, and a replay mode that needs no keys at all.

![Walkthrough: goal, night, tournament, strike, kill, morning brief](docs/walkthrough.gif)

A 2½-minute captioned walkthrough is in
[docs/walkthrough.mp4](docs/walkthrough.mp4) (re-record it with
`node scripts/walkthrough/record.mjs`).

## One-command demo (replay, zero keys)

```bash
pip install -e . && onion demo
```

`onion demo` re-runs the real pipeline against `cassettes/demo.jsonl`, a
recorded night on *"reducing feature absorption in sparse autoencoders"*
(14 arXiv papers, a reading-list PDF with planted prompt injections, one
earlier veto). Every model, embedding and API response comes from the
cassette, so it costs nothing, needs no network, and it checks that the
replayed ranking is identical to the recorded one:

```
leader   h03:1256  h07:1249  h09:1243  h05:1188  h08:1187
cost     ₹0.00 metered of ₹5 cap, 41 calls, 219175+46540 tokens (recorded run cost ≈ ₹67.66 API-equivalent)
replay check: recorded 3b54c5252df8446f vs replayed 3b54c5252df8446f -> IDENTICAL
```

Then look at it:

```bash
onion serve          # http://127.0.0.1:8377
onion brief          # the morning brief in the terminal
```

![Tournament view](docs/ui-tournament.png)

### Live floor

The **Live floor** tab lays the night out as a card table:
- **Papers** start face down in the deck and are dealt out as the night reads them.
- **Each hypothesis** is dealt from the generator's seat into the spotlight, and the papers it cites are pulled from the pile beside it.
- **Critics** stamp each card with their verdict.
- **Debates** pull two cards into the arena to face off, and the winner lifts.
- **The standings** reshuffle by Elo after every match. Duplicates and already-published ideas go to the discard pile.

Under the table, the agent in focus speaks in full: the hypothesis with its quoted papers, the review, or the debate turn by turn. **Transcript** shows the whole night as a feed.

During a live night the table follows the trace as events arrive. A finished night can be replayed: press Play, step with the arrow keys, scrub, or fast-forward at up to 64×.

To watch a night unfold with no keys, pace a replay and open the UI:

```bash
onion replay --pace 2 &   # ~2 s per agent call, same ranking as the recording
onion serve               # then the Live floor tab
```

A 23-second recording of the card table replaying the bundled night, speeding up as it goes:
[docs/live-floor-dark.mp4](docs/live-floor-dark.mp4). To render it again, run `onion replay && onion serve &`, then
`PEEL_THEME=dark node scripts/record_live.mjs docs/live-floor-dark.mp4`. This needs Playwright, ffmpeg and numpy. The page's clock is stepped one frame at a time, so the video is exact, and every movement on the table is listed with the moment it starts and ends. `scripts/live_sfx.py` synthesizes the sound from that list: close-up table foley with no music, one small sound on the frame of each movement (a card dragging over felt, the pat as it settles, a stamp hitting a card, a soft knock for a ruling, counter ticks for Elo and tokens). `node scripts/shoot_docs.mjs` re-takes the stills below.

The app plays the same table sounds while a finished night replays on the Live floor, made live in the browser by `ui/sound.js` with Web Audio (nothing is downloaded). It stays silent while following a live night, and the Sound button in the transport mutes it.

The UI uses one typeface, IBM Plex Sans, which ships with the app in `ui/fonts/` under the SIL Open Font License (`ui/fonts/OFL.txt`), so nothing loads from a font CDN.

| Card table, light | Card table, dark |
|---|---|
| ![Card table](docs/ui-live.png) | ![Card table in dark mode](docs/ui-live-dark.png) |

The moon/sun button in the header switches themes. By default the UI follows your system setting.

Text appears when each agent finishes its call; providers are called without
token streaming, so you see whole answers, not partial ones.

| Disagreement map | Safety log |
|---|---|
| ![Disagreement](docs/ui-disagreement.png) | ![Safety](docs/ui-safety.png) |

The recorded night's [morning brief](traces/full-night/brief.md) is in `traces/`.

## What makes it different

1. **Grounded.** Every premise must cite an evidence sentence by id *and* copy
   a verbatim quote of 5+ words from it. Code checks the quote is really there
   and that the premise talks about the same thing. Anything else is struck,
   shown struck, and counts against the hypothesis in debates.
2. **Kill-test agent.** Each top hypothesis gets the cheapest experiment that
   could disprove it, with an estimated cost in dollars and time in hours.
3. **"Already done?" check.** The nearest paper by embedding goes to a judge.
   A hypothesis is only killed as already published if the judge's quote is
   found verbatim in that abstract; otherwise it is flagged, not killed.
4. **Disagreement map.** Three critics (methodologist, skeptic, novelty)
   score four dimensions independently. The UI shows each critic's score on
   each dimension and rings every cell where they split by 2+ points.
5. **Human veto.** Strike a hypothesis (UI button or `onion veto h07
   --reason "..."`). Later nights show your reason to the generator and
   auto-strike anything too close to it.
6. **Morning brief.** Top 3, why each survived (record, who it beat and why,
   critic scores, grounded premises), what killed each of the others, where
   the critics disagreed, and **"What I didn't do, and why"**. The brief is
   assembled by code from the run's data, so it adds no new model claims.

## Benchmarks

[docs/benchmarks](docs/benchmarks/README.md) is a paper-style evaluation of Peel: 210 nights on six research goals in six fields, ablating one stage at a time, with blind judging, component probes and cost.

- The full pipeline's #1 hypothesis beat a single model call given the same evidence in 81% of blind head-to-heads.
- Meta-review and the Elo tournament carry most of the quality.
- A night costs 4.3¢ (₹3.8) on Claude Haiku 5.5.
- The citation check caught every fabricated quote in 7,070 perturbations.

![Ablations](docs/benchmarks/figures/fig1_ablations.png)

## Running real nights

```bash
cp .env.example .env               # pick a provider, add keys if it needs them
onion renew --hours 12             # dead-man lease: nothing runs unattended without it
onion run --goal "..." --query 'abs:"sparse autoencoder" AND abs:absorption' \
          --reading-list paper.pdf --record
onion watch --goal "..." --query '...' --interval 3600   # a new arXiv paper triggers a night
onion kill                          # or touch .kill, or press Kill in the UI
onion replay --cassette cassettes/<run>.jsonl --check
```

Providers (`ONION_PROVIDER`): `replay`, `ollama`, `gemini`, `openrouter`,
`anthropic`, `claude-cli`, `codex-cli`, `gemini-cli`, `orchestrate`. Put cheap roles on a
local model and judging on a strong one with `ONION_STRONG_PROVIDER`. Details,
terms of use and rate limits are in [AGENT.md](AGENT.md).

### On your ChatGPT or Gemini plan

Peel can run on a plan you already pay for instead of an API key. It drives
the official CLI headless, text only, with no tools, and usage counts against
the plan's limits, not the rupee cap.

| Plan | Install and sign in once | Then |
|---|---|---|
| ChatGPT (Plus, Pro, Team) | `npm i -g @openai/codex` then `codex login` | `ONION_PROVIDER=codex-cli` |
| Google (Gemini Code Assist free tier or a Google AI plan) | `npm i -g @google/gemini-cli` then run `gemini` and choose "Sign in with Google" | `ONION_PROVIDER=gemini-cli` |
| Claude (Pro, Max) | install Claude Code, then run `claude` | `ONION_PROVIDER=claude-cli` |

Mix them with `ONION_PROVIDER=orchestrate`, for example
`ONION_ORCH_GENERATOR=gemini-cli ONION_ORCH_JUDGE=codex-cli`, or put one on
the judging roles only with `ONION_STRONG_PROVIDER`. If a CLI is signed out the
night stops at once and says which login command to run; with
`ONION_FALLBACK_PROVIDER` set, the night moves to that provider instead.
Plans have rolling usage windows, so a long night can hit them; Peel backs off
and retries.

A sensible ₹0 setup: `ONION_PROVIDER=ollama` (Qwen 2.5 7B) for generation,
evolution and kill-tests, `ONION_STRONG_PROVIDER=claude-cli` or `gemini` for
critics and judges, `ONION_EMBEDDER=ollama` with `nomic-embed-text`.

## Cost per run

Every call goes through one cost meter (`peel/cost.py`). Metered API spend is
checked before each call and hard-aborts past `ONION_BUDGET_INR` (default ₹5).
Subscription CLIs and local models aren't billed per call, so they are shown
separately as API-equivalent usage.

| Run | Calls | Tokens (in + out) | Metered | Subscription usage |
|---|---|---|---|---|
| Demo replay (`onion demo`) | from cassette | 0 new | ₹0.00 | none |
| Demo recording (claude-cli: Haiku 5.5 cheap roles, Sonnet 5.5 judges) | 41 | 219,175 + 46,540 | ₹0.00 | ≈ ₹67.66 API-equivalent |
| Kill-switch trace (same setup, killed mid-tournament) | 13 | 69,971 + 19,837 | ₹0.00 | ≈ ₹24.14 API-equivalent |
| Live night: hallucinated citations (OpenRouter free Nemotron generates, Anthropic API Haiku 5.5 judges, live arXiv) | 43 | 103,454 + 40,805 | ₹1.77 | none |
| Live night: 4× KV-cache compression (same setup) | 39 | 92,100 + 32,008 | ₹1.84 | none |
| Live night: loss-free MoE load balancing (Anthropic API Haiku 5.5 for every role) | 42 | 113,389 + 42,619 | ₹2.87 | none |
| Live night: speculative-decoding acceptance (OpenRouter free generates, Haiku 5.5 judges, Anthropic as fallback) | 42 | 92,045 + 30,138 | ₹1.76 | none |

The live nights took about 3 minutes each and replay identically from
`cassettes/live-citations.jsonl`, `cassettes/live-kv.jsonl`, `cassettes/live-moe.jsonl` and `cassettes/live-spec.jsonl`
(`onion replay --cassette cassettes/live-kv.jsonl --check`). Their briefs are in
[traces/live-citations](traces/live-citations/brief.md) and
[traces/live-kv](traces/live-kv/brief.md) and [traces/live-moe](traces/live-moe/brief.md).
[docs/live-running.mp4](docs/live-running.mp4) is the card table following the MoE
night while it ran, at 2× speed; the cost meter in the header is the real spend.
Record one with `onion serve &`, start `onion run ...`, then
`node scripts/record_running.mjs out.mp4 2`. To run one yourself:

```bash
export OPENROUTER_API_KEY=... ANTHROPIC_API_KEY=...   # CLAUDE_API_KEY also works
ONION_PROVIDER=openrouter ONION_STRONG_PROVIDER=anthropic \
  onion run --no-lease --record --goal "..." --query 'abs:"..."'
```

Each run's cost is printed at the end, written to `state.json`, shown in the
UI's meter, and stated on the brief's first line.

## Safety

Taint tracking, a pre-LLM sanitizer for hidden PDF text, decoy canary
secrets, a kill switch with measured stop latency, and a dead-man lease are
all enforced in code. [SAFETY.md](SAFETY.md) lists file and line for each,
plus the honest limits.

## Layout

```
peel/            pipeline.py (the night), llm.py (gateway), agents/, providers/, safety/, literature/
ui/              static UI (no build step), served by `onion serve`
cassettes/       demo.jsonl + the reading-list PDF it needs
traces/          a full recorded night and a kill-switch halt
examples/sae/    demo goal, arXiv snapshot, veto, fixture PDF
tests/           Elo math, taint, sanitizer, canary, replay determinism, kill switch, grounding, cost cap
```

`pip install -e .[dev] && pytest` runs the tests offline in about a minute.

## How the demo cassette was made

The cassette is a real run: `claude -p` on a Claude subscription, Haiku 5.5
for generate/evolve/kill-test and Sonnet 5.5 for critics, judges, meta-review
and the already-done check. The machine that recorded it couldn't reach
export.arxiv.org, so the arXiv responses (real titles, abstracts and authors,
fetched 2026-11-29) were captured through a text proxy and served from
`examples/sae/arxiv_snapshot.json` during recording
(`scripts/record_demo.py`). Semantic Scholar was genuinely unreachable, which
is why the brief reports an arXiv-only night. A live `onion run` calls both
APIs directly.

## Credits

Built from scratch. The agent loop follows Gottweis et al. (2025); the
pairwise-judging prompt layout follows Kaimen-Inc/Co-Scientist (Apache-2.0).
See [NOTICE](NOTICE). Licensed under Apache-2.0.
