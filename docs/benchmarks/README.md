# Benchmarking Peel: ablations, component probes and cost

*Peel benchmark report, 29 November 2026. Everything here can be re-run from `bench/` (see [Reproducing](#reproducing)).*

## Abstract

We ran **210 full research nights** of Peel on **six research goals in six fields**, all on Claude Haiku 5.5. The runs cover the shipped pipeline, six single-stage ablations, a single-call baseline, a test-time-compute sweep, and the pipeline again after fixes. An independent model (Claude Sonnet 5.5) judged what each night would put in the morning brief. It judged blind, by rubric and in 750 head-to-head comparisons. Four probes with known answers tested the deterministic parts: the citation check, the "already done?" check, near-duplicate detection and Elo ranking.

The main findings:

1. **The pipeline beats a single model call.** The full pipeline's #1 hypothesis won 81% of blind head-to-heads against a single-call baseline that saw the same evidence (95% CI 67–92%). The second judge agrees (92%). The gain is mostly in specificity (6.5 vs 5.5 out of 10) and plausibility.
2. **Meta-review and the tournament carry the quality.** Removing meta-review drops the head-to-head win rate to 28% [14, 44]. Removing the Elo tournament drops it to 33% [19, 50]. Removing evolution, dedupe, reflection or the grounding check made no difference we could detect at n = 18 nights.
3. **More rounds help up to about four.** Six rounds beat one round in 83% of head-to-heads [67, 96]. The rubric score peaks at four rounds, while cost grows linearly (1.5¢ → 9.4¢ per night).
4. **The benchmark found real bugs, and we fixed them.** With the original output-token caps, 40% of hypotheses silently lost one or more critic reviews: a six-card critic batch was cut off mid-JSON and parsed as a single review. 59% of kill-tests were also truncated. A provider error in meta-review ended the whole night (2 of 192 nights). After the fix, 100% of hypotheses get all three reviews and no call needs a JSON repair. Old cassettes still replay identically.
5. **The deterministic guards work, with two caveats.** The citation check caught 100% of fabricated quotes, wrong citations and dropped words, and never struck a valid quote (7,070 perturbations). An independent judge rated 64% of "grounded" premises fully supported and 35% partially supported, so the check verifies the quote but not everything the premise adds. The default **hash embedder never catches a reworded duplicate** at its 0.72 threshold (0% recall). bge-small catches 38% at zero false positives. **Fixed after the study** with a two-stage check (similarity shortlist, then a judge call): 96% of paraphrases caught, 0 of 48 different-mechanism rewrites flagged (§9).
6. **A night costs 4.3¢ (₹3.8) on Haiku 5.5, under the ₹5 cap.** The tournament accounts for 39% of the spend.

Total API spend for the whole study: **$15.22** (pipeline nights $8.02, judging $6.68, probes $0.47). OpenRouter's free models were also planned as a cross-family judge, but the account had used up its daily free quota.

---

## 1. Setup

**Research goals.** We used six goals in different fields. Each has a frozen corpus of the top 20 arXiv results for its query, fetched once (`bench/data/corpora/`), so every variant and seed reads exactly the same literature.

| Slug | Field | Goal |
|---|---|---|
| sae-absorption | ML interpretability | Reduce feature absorption in sparse autoencoders trained on LM activations |
| reward-hacking | ML alignment | Detect and prevent reward hacking in LMs trained with RL |
| kv-cache | ML systems | Compress the KV cache of long-context LMs without losing accuracy |
| diffusion-memorization | Generative models | Reduce training-data memorization in text-to-image diffusion |
| protein-fitness | Computational biology | Make protein fitness predictors generalise far from training data |
| battery-degradation | Materials / energy | Predict Li-ion battery degradation from the first few cycles |

**Pipeline.** The shipped `Night` ran 3 rounds with 2 hypotheses per generation strategy, 24 evidence sentences and a top-3 brief. Every role used `claude-haiku-5-5` at effort `low`. The response cache was disabled, so every seed made its own calls.

**Variants** (`bench/night.py`). Each ablation removes exactly one stage and leaves everything else unchanged.

| Variant | What changes |
|---|---|
| full | the shipped pipeline |
| − reflection | no critic reviews; tournament, evolution and meta-review run without them |
| − Elo tournament | rank by mean critic score; no debates |
| − evolution | later rounds generate a fresh batch (same pool size) instead of evolving winners |
| − grounding check | every cited premise is shown as "supported" without checking the quote |
| − proximity dedupe | near-duplicate filter off |
| − meta-review | no feedback between rounds |
| single-call baseline | one call, same evidence and instructions, asked for its 3 best hypotheses, ranked |

The matrix was 6 topics × 8 variants × 3 seeds = 144 nights. The compute sweep added 1, 2, 4 and 6 rounds × 6 topics × 2 seeds (48 nights). The post-fix re-run added 18 nights.

**External judge** (`bench/judge.py`). Claude Sonnet 5.5 at effort low never saw variant names, Elo, reviews or grounding marks. It ran two protocols:
- *Rubric.* Each brief hypothesis (and every hypothesis of `full` nights) was scored 1–10 on novelty, plausibility, testability, specificity, relevance and overall. The judge is told 5 is typical and 8+ is rare.
- *Pairwise.* Within each (topic, seed), the #1 hypothesis of each variant was compared with every other variant's #1. Comparisons against `full` were judged in both orders. Rankings use a Bradley–Terry fit with bootstrap CIs over (topic, seed) groups.
- *Second judge.* Haiku 5.5 re-judged the 252 comparisons against `full`. We planned a cross-family judge (free OpenRouter models), but every free model returned `free-models-per-day` 429s tonight, so it is not in this report.

All intervals are 95% percentile bootstraps (2,000 resamples, or 300 for Bradley–Terry).

## 2. What each stage is worth (ablations)

![Fig. 1](figures/fig1_ablations.png)
![Fig. 3](figures/fig3_head_to_head.png)

| Variant | Win rate vs full (Sonnet) | BT strength vs full | Judge overall, #1 | Judge overall, top-3 | Valid premises in brief | Cost / night | Calls |
|---|---|---|---|---|---|---|---|
| Full pipeline | — | 0 (ref.) | 4.94 [4.67, 5.22] | 4.98 [4.81, 5.15] | 99% | 4.28¢ | 63 |
| − reflection | 61% [44, 78] | 0.13 [−0.54, 0.85] | 4.83 [4.61, 5.06] | 4.87 [4.74, 5.00] | 100% | 3.10¢ | 53 |
| − Elo tournament | 33% [19, 50] | −0.49 [−1.28, 0.15] | 4.78 [4.50, 5.06] | 4.96 [4.80, 5.13] | 98% | 2.54¢ | 31 |
| − evolution | 42% [25, 58] | −0.31 [−1.10, 0.39] | 4.94 [4.72, 5.22] | 4.91 [4.78, 5.04] | 100% | 4.38¢ | 66 |
| − grounding check | 58% [42, 75] | 0.13 [−0.70, 0.95] | 4.83 [4.61, 5.06] | 4.98 [4.87, 5.09] | **88%** | 4.25¢ | 63 |
| − proximity dedupe | 47% [31, 64] | −0.05 [−0.94, 0.83] | 4.89 [4.61, 5.17] | 4.89 [4.72, 5.06] | 99% | 4.33¢ | 63 |
| − meta-review | **28% [14, 44]** | **−0.89 [−1.60, −0.22]** | 4.78 [4.56, 5.00] | 4.94 [4.81, 5.07] | 100% | 4.06¢ | 61 |
| Single-call baseline | **19% [8, 33]** | **−1.11 [−1.86, −0.44]** | 4.61 [4.39, 4.83] | 4.72 [4.57, 4.85] | 99% | 0.14¢ | 1 |

How to read these results:

- **Single call vs the pipeline is the clearest result.** The baseline won 7 of 36 order-balanced comparisons (sign test p = 0.0003; the two orders of a pair are not independent, so treat p as indicative). The Haiku judge gives 8%. The rubric locates the gap (Fig. 2): specificity 5.5 vs 6.5, plausibility 5.1 vs 5.5, testability 7.1 vs 7.3. Novelty does not differ.
- **Meta-review is the stage that matters most.** It is the only single-stage ablation whose Bradley–Terry interval excludes zero. Its feedback ("recurring flaws", "do more of") is the only channel through which round-1 lessons reach rounds 2–3.
- **The tournament matters, judging by head-to-heads:** 12 of 36 wins without it, p = 0.065. Without debates the pipeline ranks by critic means, and critic means track the external judge poorly (§4). Dropping the tournament also halves the cost, which makes it the main quality/cost dial.
- **Reflection, the grounding check, dedupe and evolution show no measurable effect on judged quality** at this sample size. Two caveats apply. First, in these v1 nights reflection was partly broken: 40% of hypotheses lost at least one review to truncation (§6), so the reflection ablation understates it. Second, reflection shifts the profile rather than the total: without critics, plausibility falls (5.5 → 4.9) and novelty rises (4.2 → 4.5).
- **The grounding check is a safety property, not a quality one.** Without it the judge likes the brief just as much, but **12% of the premises it shows are false citations** (quote not in the cited sentence, or the premise says something the sentence does not), against 1% with the check. A judge that does not open the papers can't see this. A reader who does would.

![Fig. 2](figures/fig2_criteria.png)
![Fig. 4](figures/fig4_topics.png)

Per topic (Fig. 4), the pipeline is strongest on reward hacking (5.4) and diffusion memorization (5.3), and weakest on KV-cache compression (4.6). The single-call baseline is at or below the full pipeline on every topic.

## 3. Test-time compute

![Fig. 11](figures/fig11_scaling.png)

| Rounds | Hypotheses | Calls | Cost / night | Judge overall, #1 | Judge overall, top-3 |
|---|---|---|---|---|---|
| 1 | 6 | 25 | 1.5¢ | 4.50 [4.25, 4.75] | 4.72 [4.53, 4.89] |
| 2 | 8.8 | 42 | 2.8¢ | 4.75 [4.50, 5.00] | 4.81 [4.64, 5.00] |
| 3 (default) | 10.8 | 63 | 4.3¢ | 4.83 [4.50, 5.17] | 4.97 [4.78, 5.17] |
| 4 | 13.3 | 82 | 5.7¢ | **5.25** [4.92, 5.58] | **5.19** [5.06, 5.33] |
| 6 | 18.2 | 133 | 9.4¢ | 5.00 [4.75, 5.25] | 5.11 [4.97, 5.25] |

In head-to-heads, 6 rounds beat 1 round 20 of 24 times (83%), and 3 rounds beat 1 round 17 of 24 times (71%). Quality rises with rounds up to 4 and then flattens, while cost rises linearly. **Four rounds is the better default if the cap allows: 5.7¢ ≈ ₹5.0, right at the ₹5 nightly cap.** We kept 3 as the default and recommend `--rounds 4` when the cap is raised.

## 4. The Elo tournament: convergence, sample efficiency, validity

![Fig. 5](figures/fig5_elo.png)

- **Reference order.** For each topic we re-judged every pair of the seed-1 pool in both orders (516 matches, Haiku, the pipeline's own compare prompt) and fitted Bradley–Terry. The night's actual Swiss-style Elo ranking (about 31 matches) agrees with that reference at Kendall τ = 0.69 [0.58, 0.81]. That is about what 30 random matches achieve (τ = 0.73). τ plateaus at about 0.89 after 66 matches, the noise ceiling of the judge itself.
- **In-night convergence** (Fig. 5a) is still steep in round 3. Late hypotheses enter the ranking late, so the night's order is not settled when it ends. This matches §3: a 4th round helps.
- **Validity.** Within a night, Elo correlates with the external judge's overall score at Spearman ρ = 0.33 [0.19, 0.46]. That is positive but modest: the tournament's preferences and the outside judge's overlap without matching.
- **Position bias.** The pipeline's Haiku judge picks the first-shown hypothesis 57% of the time and gives the same verdict in both orders 82% of the time. The Sonnet judge is at 54% and 81%. Peel already randomises the presentation order per match (seeded), which cancels the bias in expectation. This is why that matters.

## 5. Reflection: do the critics agree?

![Fig. 6](figures/fig6_critics.png)

- **Inter-critic reliability** (Krippendorff's α, ordinal, 590 hypotheses with three reviews): plausibility 0.63, testability 0.52, grounding 0.52, novelty 0.47. All are below the 0.667 "tentative" bar. **Verdict agreement** (accept/revise/reject) is Fleiss κ = 0.36. The critics see the same thing from different angles, which is the intent of the methodologist/skeptic/novelty personas, but it means a single critic's number is noisy.
- **Critics vs the external judge:** mean critic score vs judge overall, ρ = 0.12. Per dimension: plausibility 0.41, testability 0.29, novelty 0.20. The critics' *plausibility* agrees with the outside judge. Their *novelty* barely does.
- Practical consequence: the critic scores are a weak ranking signal. Peel uses them for discussion (the disagreement map) and as debate context, not to rank, and these numbers support that design. Ranking by critic mean is exactly the "− Elo tournament" ablation, which lost.

## 6. Bugs the benchmark found, and the fix

![Fig. 12](figures/fig12_fix.png)

Traces from the 192 v1 nights showed three problems. All were invisible in the brief.

| Symptom | Measured | Cause |
|---|---|---|
| Critics silently review nothing | 133 of 323 six-card round-1 critic calls (41%, all v1 variants with critics) returned **0 reviews**; in `full`, 40% of hypotheses lacked a full set of 3 | `max_tokens=2000` cut the JSON array off; the parser's fallback found the first *inner* review object, which has no `reviews` key |
| Kill-tests truncated | 59% of kill-test calls hit the 900-token cap and needed a repair call | cap sized for older, terser models |
| Night ends on one 429 | 2 of 192 nights (1%) stopped at meta-review with status `running` | meta-review caught only `ValueError`/`KeyError` |

**Fix** (`peel/pipeline.py`):
- Output caps v2: reflect gets 800 + 600 × cards, kill-test 2000, evolve 3000, generate 4000, debate 2500, compare 1500, meta-review 2000, already-done 1000.
- A critic that returns no usable reviews now counts as a failure and says so in the notes.
- Meta-review failures from any provider error are noted and the night goes on.
- The caps version is written into new cassettes. Cassettes without it replay with the v1 caps, so `onion demo` and all bundled cassettes still replay to identical rankings.

**After the fix** (18 nights, same topics and seeds): **100%** of hypotheses got all 3 reviews (was 60%), **0%** of calls needed a JSON repair (was 4.6%), and kill-test coverage of the brief was 100% (was 98%). Cost per night went from 4.28¢ to 4.50¢ (+5%). Judged quality did not change measurably: v2 vs v1 won 47% [31, 64], and v2 vs the single-call baseline won 83% [69, 94]. The fix makes the pipeline do what it claims; it does not by itself make the ideas better.

## 7. Grounding: the citation check

![Fig. 7](figures/fig7_grounding.png)

**Adversarial probe** (no model, `bench/probes.py grounding`). We took 707 premises the checker had grounded and applied 10 perturbations to each:

| Perturbation | Should | Handled correctly |
|---|---|---|
| fabricated quote (2 words changed) | strike | 100% |
| wrong citation (another evidence sentence) | strike | 100% |
| nonexistent citation (`E99`) | strike | 100% |
| one word dropped from the quote | strike | 100% |
| quote cut to 3 words | strike | 100% |
| no citation | strike | 100% |
| premise swapped for an unrelated one, quote kept | strike | **92.6%** |
| upper-case + extra spaces | pass | 100% |
| curly quotes and punctuation | pass | 100% |
| unchanged | pass | 100% |

The only gap is the lexical overlap test behind "premise says something the cited sentence does not". An unrelated premise that happens to share two stems with the sentence passes 7.4% of the time.

**Entailment audit** (Sonnet, 145 premises). Of premises the checker *grounded*, 64% are fully supported by the cited sentence, 35% partially (the premise adds a claim the sentence doesn't make), and 1% unsupported. Of premises it *struck for drift*, 0% are supported, 73% partial and 27% unsupported, so those strikes are justified. The check is a strong guard against fabricated and misattributed quotes. It cannot catch over-claiming around a real quote. In the brief, that is worth a "partially supported" mark rather than a struck line.

Among real premises across all nights, 91% of strikes are drift (234), 5% are a quote not in the sentence (13), and 4% a missing or short quote (11). The models almost never fabricate a quote. They stretch what a real one says.

## 8. "Already done?" check

![Fig. 8](figures/fig8_novelty.png)

**Probe.** For 8 papers per topic, Haiku wrote (a) a *restatement* of the paper's main result as if it were a new hypothesis, which should be killed, and (b) a *mutation* with a different core mechanism and a prediction the paper doesn't report, which should survive. Each went through Peel's own path: hash-embedding retrieval over the topic corpus, then the already-done judge, then the verbatim-quote gate. 76 of 96 cases completed; the other 20 failed with a model or JSON error and were dropped.

- Retrieval found the source paper first 91% of the time (top-3: 96%).
- **Kill** (already published *and* quote verified): **precision 100%, recall 98%**, 0 of 29 mutated ideas killed.
- **Flag** (already published *or* partially): recall 100%, but 59% of mutated ideas were also flagged "partially". That is the right outcome for a flag, since they share the paper's setting, and it is why Peel flags these instead of killing them.
- The verbatim-quote gate never had to overrule a wrong kill in this probe. It is a guard for harder cases than these.

This probe is the easy case: the restatement is written from the very abstract it is checked against. Real overlap with a paper that is *not* in the corpus is out of scope, because the check can only find what retrieval fetched.

## 9. Proximity dedupe

![Fig. 9](figures/fig9_dedupe.png)

**Probe.** We used 168 pairs from the seed-1 full nights: 48 Haiku paraphrases of a pipeline hypothesis (duplicates), 48 "same setting, different mechanism" rewrites (hard negatives) and 72 pairs of different hypotheses from the same night (easy negatives).

| Embedder | Threshold | Paraphrases caught | False positives (all / hard) | AUC (all / hard) |
|---|---|---|---|---|
| hash (default) | 0.72 | **0%** | 0% / 0% | 0.80 / 0.68 |
| bge-small-en-v1.5 (fastembed) | 0.92 | 38% | 0% / 0% | 0.92 / 0.87 |

The default hash embedder only catches near-verbatim copies. Its highest paraphrase similarity was 0.54, far below 0.72, and no threshold separates paraphrases from different ideas cleanly: at 0.35 it catches 38% but flags 21% of hard negatives. bge-small separates them much better. Recommendation: use `ONION_EMBEDDER=fastembed` (`pip install peel[embed]`) for real nights. bge-small downloads from Hugging Face on first use. We left the default as it is because the bundled cassettes were recorded with it. This also explains why the dedupe ablation shows no effect: with the hash embedder, dedupe almost never fires.

**Fix: shortlist, then judge (30 November).** Similarity cannot tell "reworded" from "different idea on the same topic", so it now only builds a shortlist. Every earlier active hypothesis with similarity at or above a low floor (hash 0.20, bge 0.80) or title overlap of 0.4 or more goes on it, up to three per new hypothesis. One strong-role call (`prompts.same_idea`) then decides whether the new idea is one of them, only reworded. An evolved child is never checked against its own parent, because refining a parent is the evolver's job and the tournament decides between them. We re-ran the same 168 pairs through the judge prompt on Haiku 5.5 (`python -m bench.probes dedupe_judge`, $0.03):

| Check | Paraphrases caught | Different mechanism flagged | Other same-night pairs flagged |
|---|---|---|---|
| hash at 0.72 (before) | 0 / 48 | 0 / 48 | 0 / 72 |
| hash shortlist (0.20) + judge | **46 / 48** | **0 / 48** | 6 / 70 |
| bge shortlist (0.80) + judge | 46 / 48 | 0 / 48 | 8 / 70 |

Of the six flagged same-night pairs, two are an evolved child and its parent, which the pipeline never compares. Two are siblings evolved from the same parent, and two are independent ideas that propose closely overlapping designs, so none is a clear false positive. In a live 2-round night on the SAE goal, the check made 7 calls (about 1,400 input tokens each, ₹0.12 in total) and set aside two reworded repeats at hash similarity 0.46 and 0.42, which the old filter would have kept. Cassettes recorded before the fix replay without it (`semantic_dedupe` defaults to off for them).

## 10. Cost and latency

![Fig. 10](figures/fig10_cost.png)

One full night on Haiku 5.5 averages 63 calls, 154k input tokens and 55k output tokens: **4.28¢ ≈ ₹3.77**, under the ₹5 cap. By stage, the tournament takes 1.67¢ (39%), reflection 0.90¢, evolution 0.78¢, generation 0.36¢, kill-tests 0.26¢, meta-review 0.20¢ and already-done 0.12¢. Median call latency is 2–9 s by stage. A night takes 2–4 minutes of wall-clock time, measured with 20 nights running at once on one API key, so real single-night runs are faster.

## Limitations

- **The judges are models, not domain experts, and come from the same family as the generator.** Sonnet judging Haiku's output could share blind spots. The planned cross-family judge was blocked by OpenRouter's daily free quota. The Haiku second judge agrees with Sonnet on 75% of comparisons (Cohen's κ = 0.47, on whether `full` won).
- **The rubric is compressed:** most hypotheses score 4–6. Head-to-heads are more sensitive than absolute scores, which is why we lead with them.
- **n = 18 nights per ablation.** Effects smaller than about 15 points of win rate are below what this design can detect. "No measurable effect" is not "no effect".
- **v1 nights had the reflection bug** (§6). The ablations measure the pipeline as shipped at that time.
- **Probes are synthetic.** Paraphrases, restatements and mutations were written by Haiku.

## Reproducing

```bash
pip install -e '.[dev,bench]'
export ANTHROPIC_API_KEY=...            # Claude_api_key also works
python -m bench.corpora                 # frozen corpora are already in bench/data/corpora
python -m bench.run_matrix --seeds 3 --jobs 8                      # 144 ablation nights, ~$6
python -m bench.run_matrix --seeds 2 --variants full_r1 full_r2 full_r4 full_r6
python -m bench.run_matrix --seeds 3 --variants full_v2
python -m bench.judge rubric && python -m bench.judge pairwise && python -m bench.judge second
python -m bench.probes grounding        # free
python -m bench.probes entail && python -m bench.probes novelty && python -m bench.probes dedupe && python -m bench.probes dedupe_judge && python -m bench.probes elo
python -m bench.analyze                 # figures (PNG + PDF), results.json
```

Each step resumes where it stopped. Raw runs, traces and judgements go to `bench/out/`, which is git-ignored. Every number in this report is in [`results.json`](results.json). The raw outputs of this run (210 nights with traces, all judgements and probes) are in the project files as `peel/bench/bench-out-2026-11-29.tar.gz`.
