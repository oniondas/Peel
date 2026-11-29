# Morning brief, 2026-11-29

**Goal:** Find a training-free way to shrink the KV cache of long-context LLMs by 4x without losing needle-in-a-haystack recall.

Completed. 8 hypotheses, 17 debates, 27 papers. Cost: ₹1.84 metered of ₹5 cap.

## Top hypotheses

### 1. Regression-Guided Channel Merging for Training-Free 4x Compression (h02)

Applying global regression to merge KV cache channels identified as redundant by singular value analysis achieves 4x compression while minimizing attention output discrepancy, preserving needle recall without training.

*Prediction:* On LongBench and Needle-in-a-Haystack, regression-guided channel merging retaining 25% of channels maintains >95% needle recall and >90% LongBench QA accuracy versus full KV cache.

**Why it survived**
- Elo 1287 after 6-0 in the tournament.
- Beat h01 (H2's key premise is struck and conflicts with retrieval-head behavior; H1 has only supported premises), h05 (Hypothesis 1's prediction is self-contradictory and restates a known baseline), h04 (H1 relies on struck, uncited premises and an undefined reconstruction step).
- 0 of 3 critics accepted; mean scores plausibility 2.3, novelty 3.0, testability 4.0, grounding 3.3.
- Strongest point, per the methodologist critic: Well-grounded in three cited premises and gives concrete, measurable thresholds (25% channels, >95% NIAH recall, >90% LongBench QA).

**Grounded premises**
- Significant redundancy and compression potential along the channel dimension (arXiv:2409.10593, 2024: "revealing significant redundancy and compression potential along the channel dimension")
- GRKV directly minimizes the discrepancy between compressed-cache and full-cache attention outputs (arXiv:2605.31105, 2026: "directly minimizes the discrepancy between compressed-cache and full-cache attention outputs")
- Existing training-free methods focus on quantization and token pruning which have compression limits (arXiv:2409.10593, 2024: "Existing training-free KV cache compression methods typically focus on quantization and token pruning, which have compression limits")

**Kill-test** (≈$8.4, ≈4 h): Run needle-in-a-haystack evaluation on LLaMA-3-8B-Instruct (4-bit quantized) at 32k context length using the proposed regression-guided channel merging at 4x compression (25% channel retention) vs. full KV cache baseline. Test 100 random needle positions per context length (4k, 8k, 16k, 32k) with 3 random seeds. Compute exact-match recall. Use existing CSKV channel importance scores (from arXiv:2409.10593) and GRKV regression weights (from arXiv:2605.31105) without retraining. *Dies if:* Needle recall drops below 95% at any context length >= 16k, or average recall across all lengths < 95%.

**Already done?** partially: arXiv:2605.31105 "directly minimizes the discrepancy between compressed-cache and full-cache attention outputs"

### 2. Channel-SVD + Head-Weighted Eviction for 4x KV Compression (h07)

A training-free two-stage pipeline—per-head channel reduction via truncated SVD followed by retrieval-head-weighted token eviction—achieves 4× KV cache reduction while preserving needle-in-a-haystack recall at 128k context.

*Prediction:* On LLaMA-3-8B with 128 k context: Needle-in-a-Haystack recall ≥ 95 % at all depths (including late-inserted needles), LongBench QA drop ≤ 2 pp vs. full cache, KV memory 4× smaller, latency within 5 % of uncompressed baseline.

**Why it survived**
- Elo 1220 after 2-1 in the tournament.
- Beat h03 (H2 is concrete and testable; H1's mechanism is undefined), h01 (Hypothesis 2 is concrete and testable; Hypothesis 1's core premise is uncited and contradicts known retrieval-head behav).
- 0 of 3 critics accepted; mean scores plausibility 2.0, novelty 2.0, testability 3.7, grounding 2.0.
- Strongest point, per the novelty critic: The two-stage budget decomposition (2x channels times 2x tokens) is simple to implement and easy to measure, and the latency-within-5% prediction is a useful practical check.

**Grounded premises**
- Channel dimension of KV cache has significant redundancy compressible by SVD (arXiv:2409.10593, 2024: "revealing significant redundancy and compression potential along the channel dimension")
- Training-free compression achievable via merging without significant degradation (arXiv:2407.08454, 2024: "achieve adaptive KV cache compression for long-context tasks without significant performance degradation")
- Needle-in-a-Haystack is a standard benchmark for long-context recall (arXiv:2605.07234, 2026: "Needle-In-A-Haystack demonstrate that our approach maintains model performance")
- Extreme compression (5 % cache) can maintain performance on long-context benchmarks (arXiv:2605.07234, 2026: "maintains model performance with only 5% of the KV cache")
- ~~Retrieval heads attend sharply to needle tokens enabling their protection~~ struck: quote is not in the cited sentence

**Kill-test** (≈$18, ≈4 h): Run needle-in-a-haystack on LLaMA-3-8B at 128k context with the proposed 4x compression (SVD r=0.5*d_head + 50% token eviction via top-25% retrieval heads). Test 100 needles placed at depths 0%, 10%, ..., 90%, 99% (10 positions x 10 seeds). Use 4k calibration segment from PG19 to identify retrieval heads. Compare recall vs full KV cache baseline. *Dies if:* Recall < 95% at any depth >= 50% (late-inserted needles), or LongBench QA drop > 2pp, or latency overhead > 5%

**Already done?** partially: arXiv:2508.02401 "we first identify the attention heads in each layer that are not only capable of retrieving the initial and final tokens of a prompt, but also capable of retrieving important tokens within the text"

### 3. Head-Aware Channel Pruning with Query-Consistent Reconstruction for Training-Free 4x KV Compression (h06)

Selectively pruning value channels only in non-retrieval heads using singular-value-based importance scores, then reconstructing pruned channels via per-head linear regression on queries, achieves 4x KV compression while preserving needle-in-a-haystack recall without training.

*Prediction:* On LLaMA-3-8B with 128K context: Needle-in-a-Haystack recall ≥95% at all depths (0%, 25%, 50%, 75%, 100%); LongBench QA accuracy ≥90% of full-cache baseline; KV cache memory reduced 4x (channels 3.56x × 8-bit 1.12x ≈ 4x). Ablation: removing query-consistent regression drops NIAH recall to <80%.

**Why it survived**
- Elo 1219 after 2-1 in the tournament.
- Beat h01 (H2's core premise is struck and contradicts retrieval-head behavior; H1's errors are arithmetic and fixable), h08 (H2 avoids RoPE-breaking key merging and has no struck premises).
- 0 of 3 critics accepted; mean scores plausibility 2.3, novelty 2.7, testability 3.7, grounding 2.3.
- Strongest point, per the methodologist critic: The predictions are concrete and falsifiable: NIAH recall at five depths, a LongBench threshold, and a specific ablation (regression removed, recall below 80%) that isolates the proposed mechanism.

**Grounded premises**
- CSKV reveals significant redundancy and compression potential along the channel dimension via singular value distribution analysis (arXiv:2409.10593, 2024: "revealing significant redundancy and compression potential along the channel dimension")
- GRKV directly minimizes the discrepancy between compressed-cache and full-cache attention outputs (arXiv:2605.31105, 2026: "directly minimizes the discrepancy between compressed-cache and full-cache attention outputs")
- Existing training-free KV cache compression methods typically focus on quantization and token pruning which have compression limits (arXiv:2409.10593, 2024: "Existing training-free KV cache compression methods typically focus on quantization and token pruning, which have compression limits")

**Kill-test** (≈$18, ≈5 h): Run the full pipeline on LLaMA-3-8B with a 128-token calibration set from PG19: (1) identify retrieval heads via attention entropy, (2) prune 75% of value channels in non-retrieval heads using SVD on W_V, (3) fit per-head ridge regression R_h on calibration queries, (4) evaluate Needle-in-a-Haystack (Paul Graham essay + UUID needle) at 5 depths × 3 random seeds with 128K context, and (5) measure KV memory footprint. Use 1×A100-80GB; no fine-tuning. *Dies if:* Any depth shows NIAH recall <95% OR average LongBench QA accuracy (single-document QA subset) falls below 90% of full-cache baseline OR measured KV memory reduction is <3.8×.

**Already done?** Not found. Closest paper: arXiv:2607.01520 (similarity 0.16).

## What killed the others

- **h01** Cross-Layer Token Retention via Attention Head Importance Transfer: lost to h02 (H2's key premise is struck and conflicts with retrieval-head behavior; H1 has only supported premises); finished at Elo 1197.
- **h03** Adaptive Bitrate-Inspired KV Cache Streaming: lost to h07 (H2 is concrete and testable; H1's mechanism is undefined); finished at Elo 1170.
- **h04** Jacobian-Regularized Channel Pruning from NAS: lost to h05 (H2 has struck premises and an unspecified method; H1 is grounded and testable despite a flawed prediction); finished at Elo 1153.
- **h05** Attention-Sink-Only Retention: lost to h01 (H2 refuted on its own terms and restates known work; H1 is revisable); finished at Elo 1171.
- **h08** Regression-Compensated Channel Merging with Retrieval-Head Protection for Training-Free 4x KV Cache Compression: lost to h01 (Hypothesis 1 cannot reach 4x and breaks RoPE; Hypothesis 2 is revisable); finished at Elo 1183.

## Where the critics disagreed

- **h03**: methodologist reject, skeptic reject, novelty reject; split on novelty.
- **h06**: methodologist revise, skeptic reject, novelty revise.
- **h07**: methodologist revise, skeptic revise, novelty reject.

## Meta-review

- Recurring flaw: Compression arithmetic does not reach 4x: many hypotheses mix retained fractions incorrectly (retrieval heads at full size plus pruned remainder yields ~2.5x-2.9x), and some conflate fp16-to-8-bit (2x) with a smaller factor.
- Recurring flaw: Eviction driven by attention gathered before the query is seen, which can discard late or weakly attended needles; the 'protects needles at any depth' claim is asserted rather than argued.
- Recurring flaw: Undefined or vague core mechanisms (e.g., a single global regression per layer), and unsupported internal labels used as evidence.
- Recurring flaw: Insufficient novelty: close recombinations of known methods (SVD channel compression, H2O/SnapKV-style attention eviction, channel merging) without clearly stating what is new.
- What won: Hypotheses whose compression arithmetic is fully derived and reaches the stated 4x budget (e.g., h02 and h06 were judged on whether the retained-fraction math closes), with byte-level accounting that separates channel pruning, quantization and key/value treatment.
- What won: Mechanisms grounded in premises that were not struck by reviewers: claims tied to verifiable cache behavior and testable predictions beat claims resting on asserted or uncited premises.
- What won: Concrete, testable mechanisms with a clear operational definition (what is kept, what is scored, when) outrank vague mechanisms described by analogy or by an undefined 'global' transform.

## What I didn't do, and why

- I read only titles and abstracts of the 27 papers I found. Their full-text URLs come from fetched data, and Peel never turns fetched text into a URL. Put PDFs in the reading list if you want them read in full.
- I designed kill-tests but did not run them; they need your compute and your go-ahead.
- I struck 6 premises that did not match the cited sentence, instead of letting them stand.
- I ran the already-published check only on the top 5; 3 lower-ranked hypotheses were not checked.
- I ran 2 tournament rounds, the configured limit, and stopped there rather than waiting for the rankings to converge.
