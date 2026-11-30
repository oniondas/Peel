<p align="center"><img src="ui/peel.svg" alt="Peel logo" width="96" height="96"></p>

<h1 align="center">Peel</h1>

An overnight research co-scientist. Give it a research goal before bed; it
reads arXiv, proposes hypotheses, has critics tear them apart, runs an Elo
tournament of pairwise debates, evolves the winners, and leaves you a morning
brief where every factual claim quotes a real sentence from a real paper.

https://github.com/user-attachments/assets/42fd3514-1c02-472b-b05d-0914de69d2b7

*The Live floor replaying a recorded night, with sound: hypotheses dealt, stamped by critics, debated and re-ranked. Also on [YouTube](https://youtu.be/0mqA26d9ZGw).*

*A 2½-minute captioned walkthrough of the whole app is in [docs/walkthrough.mp4](docs/walkthrough.mp4).*

**At a glance**

| | |
|---|---|
| Beats a single model call | **81%** of blind head-to-heads (95% CI 67–92%), 210 benchmark nights |
| A default night | **63 calls, ~154k input + 55k output tokens**, 2–4 minutes |
| Fabricated quotes caught | **100%** of 7,070 adversarial perturbations |
| Kill switch | stopped a live night mid-tournament in **35.5 ms** |
| Try it online | **[peel.bigdas.com](https://peel.bigdas.com)**: recorded nights with no key, or run one in your browser with your own key |
| Try it locally | `uvx --from git+https://github.com/oniondas/Peel onion demo` replays a real night with zero keys |

## What it is based on

Peel is an independent, from-scratch implementation of the multi-agent loop in
Google's **AI co-scientist** paper: Gottweis et al., *Towards an AI
co-scientist*, 2025 ([arXiv:2502.18864](https://arxiv.org/abs/2502.18864)).
From the paper it keeps the core loop: **generate → reflect → rank by Elo
tournament → evolve → proximity → meta-review**, repeated over rounds so that
later rounds learn from earlier ones. The pairwise-judging prompt layout
follows [Kaimen-Inc/Co-Scientist](https://github.com/Kaimen-Inc/Co-Scientist)
(Apache-2.0; no code copied). See [NOTICE](NOTICE).

What Peel adds on top of the paper's design:

| Added in Peel | Why |
|---|---|
| **Verbatim-quote grounding**, checked in code | A premise must cite an evidence sentence *and* copy 5+ words from it, or it is struck |
| **Kill-test agent** | Each finalist gets the cheapest experiment that could disprove it, with time in hours |
| **"Already done?" check** with a quote gate | Killed as published only if the judge's quote is really in the abstract |
| **Disagreement map** | Three critics score independently; the UI rings where they split |
| **Human veto that persists** | Strike an idea and later nights avoid anything too close to it |
| **Safety enforced in code** | Kill switch, dead-man lease, taint tracking, PDF sanitizer, canary secrets |
| **Deterministic replay** | Every night records a cassette that replays to the identical ranking, offline |
| **Small and cheap** | Runs on local, free or plan-based models, with a hard nightly cap on metered spend |
| **A reproducible benchmark of every stage** | 210 nights of ablations, blind judging and probes ([below](#results)) |

## How a night works

```mermaid
flowchart LR
    goal([Research goal]) --> lit["Literature<br/>arXiv, Semantic Scholar,<br/>your reading list"]
    lit --> san["Sanitizer + taint tags<br/>(hidden PDF text removed)"]
    san --> gen

    subgraph round ["Each round (3 by default)"]
        direction LR
        gen["Generator<br/>(round 1)<br/>or Evolver"] --> ground["Grounding check<br/>verbatim quotes"]
        ground --> prox["Proximity<br/>dedupe judge + vetoes"]
        prox --> critics["3 critics<br/>methodologist, skeptic,<br/>novelty"]
        critics --> tour["Elo tournament<br/>pairwise debates"]
        tour --> meta["Meta-review"]
    end

    meta -. "lessons for<br/>next round" .-> gen
    tour --> prior["Prior art<br/>'already done?' judge,<br/>quote-verified"]
    prior --> kill["Kill-tester<br/>cheapest disproof"]
    kill --> brief(["Morning brief<br/>+ library"])
```

Every step goes through one gateway (`peel/llm.py`) that meters tokens,
records the cassette and checks the kill switch before the call is made.

```mermaid
flowchart LR
    ui["Kill button in the UI"] --> ks
    cli["onion kill"] --> ks
    file["touch .kill"] --> ks
    lease["Dead-man lease expired<br/>(onion renew --hours 12)"] --> ks
    canary["Canary secret seen<br/>in a model output"] --> ks
    cap["Metered spend<br/>past the nightly cap"] --> ks
    ks{{"Kill switch<br/>watcher polls every 50 ms"}} --> stop["Cancel the night,<br/>kill CLI subprocesses"]
    stop --> flush["Flush state, log stop latency<br/>(kill.halt in the trace)"]
```

[SAFETY.md](SAFETY.md) lists the file and line for each guard, plus the honest limits.

## The jury

Nine agents share the table each night. Three critics score every hypothesis on
plausibility, novelty, testability and grounding without seeing each other's
scores, a judge settles the head-to-heads, and the rest generate, refine and
check. Their portraits are the ones the app draws on the card table.

| Juror | Job | Character | Model, temperature |
|:---:|---|---|---|
| <picture><source media="(prefers-color-scheme: dark)" srcset="docs/jury/generate-dark.png"><img src="docs/jury/generate.png" width="72" alt="Generator"></picture><br>**Generator** | Proposes the first batch of hypotheses from the papers it reads. | The bold one. Goes past the literature, but must back every premise with a word-for-word quote or it gets struck. | Cheap, 0.9 |
| <picture><source media="(prefers-color-scheme: dark)" srcset="docs/jury/methodologist-dark.png"><img src="docs/jury/methodologist.png" width="72" alt="Methodologist"></picture><br>**Methodologist** | Critic: can it be tested? | The careful one. Wants a clean experiment and an effect that is specific and measurable. | Strong, 0.3 |
| <picture><source media="(prefers-color-scheme: dark)" srcset="docs/jury/skeptic-dark.png"><img src="docs/jury/skeptic.png" width="72" alt="Skeptic"></picture><br>**Skeptic** | Critic: is it wrong? | The doubter. Hunts for confounds, broken mechanisms and evidence that says otherwise. | Strong, 0.3 |
| <picture><source media="(prefers-color-scheme: dark)" srcset="docs/jury/novelty-dark.png"><img src="docs/jury/novelty.png" width="72" alt="Novelty critic"></picture><br>**Novelty critic** | Critic: is it new? | The one who has read everything. Marks down anything that restates a known result. | Strong, 0.3 |
| <picture><source media="(prefers-color-scheme: dark)" srcset="docs/jury/debate-dark.png"><img src="docs/jury/debate.png" width="72" alt="Judge"></picture><br>**Judge** | Runs the pairwise debates that set the Elo ranking. | The court. Weighs correctness, novelty, testability and grounding, and ignores the critics' numbers. | Strong, 0.2 |
| <picture><source media="(prefers-color-scheme: dark)" srcset="docs/jury/evolve-dark.png"><img src="docs/jury/evolve.png" width="72" alt="Evolver"></picture><br>**Evolver** | Rewrites the winners in later rounds. | The gardener. Fixes the flaws reviewers found, simplifies or combines ideas, and never settles for a paraphrase. | Cheap, 0.8 |
| <picture><source media="(prefers-color-scheme: dark)" srcset="docs/jury/metareview-dark.png"><img src="docs/jury/metareview.png" width="72" alt="Meta-reviewer"></picture><br>**Meta-reviewer** | Reads every review and debate after each round. | The coach. Spots what makes ideas win or lose and turns it into advice for the next round. | Strong, 0.3 |
| <picture><source media="(prefers-color-scheme: dark)" srcset="docs/jury/already_done-dark.png"><img src="docs/jury/already_done.png" width="72" alt="Prior-art check"></picture><br>**Prior-art check** | Asks whether a finalist is already published. | The librarian. Compares each finalist with paper abstracts, and a kill only counts if its quote is really in the abstract. | Strong, 0.0 |
| <picture><source media="(prefers-color-scheme: dark)" srcset="docs/jury/killtest-dark.png"><img src="docs/jury/killtest.png" width="72" alt="Kill-tester"></picture><br>**Kill-tester** | Designs the cheapest experiment that could disprove each finalist. | The demolition crew. Prefers open models and datasets to new training, and states the time in hours. | Cheap, 0.4 |

*Strong* roles run on `ONION_STRONG_PROVIDER` when it is set; *cheap* roles stay on
`ONION_PROVIDER`. A separate dedupe judge (temperature 0) checks each new
hypothesis against tonight's earlier ones, so reworded repeats are dropped before the critics see them.

## Results

[docs/benchmarks](docs/benchmarks/README.md) is a paper-style evaluation: 210
nights on six research goals in six fields (ML interpretability, alignment,
systems, generative models, protein fitness, batteries), all on Claude Haiku
5.5, judged blind by Claude Sonnet 5.5 with a second judge as a check.

**1. The pipeline beats a single call, and meta-review and the tournament carry it.**
Each row removes one stage; the dot is how often that variant's #1 hypothesis
beat the full pipeline's #1 in a blind head-to-head (50% = no difference).

![Head-to-head against the full pipeline](docs/benchmarks/figures/fig3_head_to_head.png)

| Variant | Wins vs full pipeline | Calls per night |
|---|---|---|
| Single model call, same evidence | **19%** [8, 33] | 1 |
| − meta-review | **28%** [14, 44] | 61 |
| − Elo tournament | 33% [19, 50] | 31 |
| − evolution | 42% [25, 58] | 66 |
| − proximity dedupe | 47% [31, 64] | 63 |
| − grounding check | 58% [42, 75], but **12% of brief premises are false citations** (1% with it) | 63 |
| − reflection | 61% [44, 78] | 53 |

**2. More rounds help up to four.** Quality rises with rounds and flattens after
four, while calls grow linearly (25 → 63 → 82 → 133).

![Quality and cost against rounds](docs/benchmarks/figures/fig11_scaling.png)

**3. The benchmark found real bugs, and they are fixed.** Output caps were cutting
critic batches off mid-JSON, so 40% of hypotheses silently lost a review. After
the fix, 100% get all three reviews and no call needs a JSON repair. Reworded
duplicates slipped past the hash filter (0% caught); a shortlist-then-judge
check now catches 46 of 48 and flags 0 of 48 genuinely different ideas.

![Before and after the fix](docs/benchmarks/figures/fig12_fix.png)

**Limits, stated plainly:** the judges are models from the same family as the
generator, the rubric is compressed (most scores 4–6, which is why head-to-heads
lead), and n = 18 nights per ablation cannot see effects under about 15 points.
More in the [full report](docs/benchmarks/README.md#limitations).

## Install

One line, no clone (Python 3.10+):

```bash
uvx --from git+https://github.com/oniondas/Peel onion demo      # run once with uv
pipx install git+https://github.com/oniondas/Peel               # or keep `onion` installed
```

From a clone, for development: `pip install -e .[dev]`. Then `onion demo`
replays a night, `onion serve` opens the UI on http://127.0.0.1:8377, and
`onion run` starts a real night (see [Running real nights](#running-real-nights)).

### Use it from Claude, Cursor or Codex (MCP)

`onion mcp` is an MCP server over stdio with tools to run a night, replay the
demo, list nights, read a brief, strike a hypothesis and pull the kill switch.
Nights use the provider in its environment, with the usual nightly cap.

No install needed with [uv](https://docs.astral.sh/uv/); the hosted site's
"Use it from your AI assistant" panel has one-click buttons for Cursor and
VS Code and copies these for Claude:

```bash
claude mcp add peel -- uvx --from git+https://github.com/oniondas/Peel onion mcp
```

With Peel installed and a provider key for real nights:

```bash
claude mcp add peel -e ONION_PROVIDER=openrouter -e OPENROUTER_API_KEY=... -- onion mcp
```

For Claude Desktop or Cursor, add to the MCP config:

```json
{ "mcpServers": { "peel": { "command": "onion", "args": ["mcp"],
  "env": { "ONION_PROVIDER": "gemini", "GEMINI_API_KEY": "..." } } } }
```

Nights write to the server's working directory; add `"--root", "/path/to/folder"`
before `"mcp"` to choose another.

## One-command demo (replay, zero keys)

```bash
onion demo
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

## The guards in detail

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
`anthropic`, `openai`, `claude-cli`, `codex-cli`, `gemini-cli`, `orchestrate`. Put cheap roles on a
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

## The hosted site

[peel.bigdas.com](https://peel.bigdas.com) is the same UI as `onion serve`,
built as static files by `scripts/build_site.py`. There is no server:

- **Recorded nights** open first and need no key. They are the cassettes in
  `cassettes/`, replayed at build time.
- **Run your own** runs the real `peel` package inside the visitor's browser
  (Pyodide in a Web Worker, `web/worker.js`). The visitor connects
  OpenRouter with its sign-in, or pastes a Gemini, OpenAI or Anthropic API
  key. The key stays in that browser and goes only to that provider; papers
  come from OpenAlex, since arXiv can't be called from a browser. Runs are
  kept in the browser's IndexedDB.
- A ChatGPT, Gemini or Claude *plan* login can't be used by a website, only
  by the official CLIs on your own machine (see above).

The page's Content-Security-Policy (in `vercel.json`) lets it talk only to
those providers, OpenAlex and the Pyodide CDN.

To deploy on Vercel: import the repository as a project with the settings in
`vercel.json` (framework "Other", root directory `./`, build command
`.venv/bin/python scripts/build_site.py dist`, output directory `dist`), then add the
domain under Settings → Domains. To try it locally:
`python scripts/build_site.py dist && python -m http.server -d dist`.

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
