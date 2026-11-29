# Morning brief, 2026-11-29

**Goal:** Find a cheap change to mixture-of-experts routing that cuts expert load imbalance without an auxiliary loss.

Completed. 9 hypotheses, 20 debates, 24 papers. Cost: ₹2.87 metered of ₹5 cap.

## Top hypotheses

### 1. Contrarian: balance via Sinkhorn normalization instead of uniform targets (h06)

The assumption that good balance means uniform expert load is wrong. Applying a cheap Sinkhorn normalization to router logits only caps the maximum expert load, so specialization can stay uneven while no expert is overloaded or collapsed.

*Prediction:* A Sinkhorn-normalized router with a max-load cap will show a higher expert-specialization score (e.g., domain-routing divergence) than a uniform-target auxiliary-loss router, while the maximum per-expert load stays within 1.2x the mean, and it will match or beat the auxiliary-loss baseline's perplexity.

**Why it survived**
- Elo 1286 after 6-0 in the tournament.
- Beat h02 (H2 offers a falsifiable max-load cap and a novel reframing; H1 mostly restates existing OT routing), h03 (H1 is distinct; H2 duplicates an existing hypothesis), h04 (Hypothesis 1 offers a more novel mechanism; Hypothesis 2 largely restates existing aux-loss-free bias updates).
- 0 of 3 critics accepted; mean scores plausibility 3.0, novelty 3.7, testability 2.7, grounding 2.0.
- Strongest point, per the skeptic critic: Reframes the goal from uniform load to capping the tail, which is a non-obvious and testable alternative to the standard balancing objective.

**Grounded premises**
- Minimal optimal transport-based routing improves sparse MoE performance without auxiliary balancing losses. (arXiv:2511.08972, 2025: "improves SMoE performance without requiring auxiliary balancing losses")
- The auxiliary load-balancing loss exacerbates homogeneity by enforcing uniform routing at the expense of specialization. (arXiv:2601.12137, 2026: "often exacerbates homogeneity by enforcing uniform routing at the expense of specialization")
- Without auxiliary balancing, routers often collapse onto a few experts. (arXiv:2506.14038, 2025: "routers often converge to using only a few experts")

**Kill-test** (≈$15, ≈5 h): Inference-only test on an existing open MoE checkpoint that was trained with an auxiliary load-balancing loss (e.g., OLMoE-1B-7B). Hold weights fixed and replace top-k routing with Sinkhorn-normalized router logits at several iteration counts and capacity caps. Run on a few thousand tokens from a multi-domain held-out set (e.g., code, math, legal, web). For each variant, record (a) held-out perplexity, (b) max per-expert load divided by mean load per layer, and (c) a domain-routing divergence score, such as Jensen-Shannon divergence between per-domain expert-usage histograms. Compare against the unmodified aux-loss router. Optionally repeat with a small router-only fine-tune of ~1k steps under each objective if the inference-only result is ambiguous. *Dies if:* Across the sweep, no Sinkhorn setting that keeps max load at or below 1.2x mean also gives higher domain-routing divergence than the aux-loss baseline, or any such setting has perplexity worse than the baseline by more than a small tolerance (e.g., 0.5%). A Sinkhorn variant that caps load but does not increase specialization also falsifies the mechanism.

**Already done?** partially: arXiv:2506.14038 "Most current load balancing mechanisms encourage a distribution over experts that resembles a roughly uniform distribution of experts per token."

### 2. Sinkhorn-normalized router logits as a loss-free balancer (h03)

Applying a few Sinkhorn iterations to the router's score matrix before top-k selection, with no auxiliary loss, will flatten expert load while keeping routing sharp enough for specialization. The normalization is a parameter-free change to the forward pass.

*Prediction:* Compared with a top-k router trained with a standard auxiliary balancing loss at matched compute, the Sinkhorn variant reduces the coefficient of variation of per-expert token counts by at least 30% and matches or beats validation loss, with no balancing loss term in the objective.

**Why it survived**
- Elo 1228 after 4-2 in the tournament.
- Beat h01 (H1 is a parameter-free, cheap change with a clearer mechanism; H2 needs unresolved dropped-token and stability handling.), h02 (H2 has a concrete, measurable prediction; H1's key metric is undefined), h05 (H1 is a parameter-free, drop-in change; H2 needs stateful machinery and has a conflicting test design).
- 0 of 3 critics accepted; mean scores plausibility 3.0, novelty 1.3, testability 3.7, grounding 3.0.
- Strongest point, per the methodologist critic: Specifies a clear numeric target (at least 30% lower CV of per-expert token counts) that is easy to measure.

**Grounded premises**
- Optimal transport-based routing improves sparse MoE performance without auxiliary balancing losses. (arXiv:2511.08972, 2025: "We show that even minimal optimal transport-based routing improves SMoE performance without requiring auxiliary balancing losses.")
- A large auxiliary loss introduces interference gradients that impair model performance. (arXiv:2408.15664, 2024: "a large auxiliary loss will introduce non-negligible interference gradients into training")
- Unbalanced expert load leads to routing collapse or increased computational overhead. (arXiv:2408.15664, 2024: "an unbalanced expert load will lead to routing collapse or increased computational overhead")

**Kill-test** (≈$18, ≈5 h): Inference-only ablation on a pretrained open top-k MoE (OLMoE-1B-7B). Insert a parameter-free Sinkhorn step (about 3-5 iterations, row and column rescaling of the softmax router scores over a token batch, then top-k) in place of the stock router. Keep the checkpoint and all other weights fixed. Over about 2M tokens of a held-out text set (e.g., a slice of C4 or WikiText-103), record per-expert token counts at every MoE layer, then compute the coefficient of variation (CV) of counts for the baseline and Sinkhorn variants, plus held-out cross-entropy/perplexity. Use 3 seeds of token batches and bootstrap confidence intervals. As a control, also run a variant that uses the baseline router with a sweep of temperature scaling to see whether any load change is just a sharpness effect. *Dies if:* The Sinkhorn variant fails to reduce mean per-layer expert-count CV by at least 30% relative to baseline (bootstrap 95% CI overlapping zero improvement), OR its held-out loss is worse than baseline by more than the seed-to-seed spread, OR the CV reduction disappears once the temperature-matched control is applied (meaning the gain is just softer routing, not balancing).

**Already done?** partially: arXiv:2408.15664 "before the top-K routing decision, Loss-Free Balancing will first apply an expert-wise bias to the routing scores of each expert"

### 3. Per-token expert admission with a max-load tail cap and EMA-quantile thresholds, rejected tokens routed to a residual path (h09)

Replace fixed top-k with per-token, per-expert admission: a token is admitted to expert e if its router score exceeds e's threshold, where thresholds are slow EMA estimates of e's score quantile, updated only from past batches. Admission is decided per token at inference with no cross-token coupling. Tokens rejected by every expert are passed through a parameter-free identity residual and counted explicitly as a dropped-compute rate. The threshold update is a tail-only controller: it raises a threshold only when an expert's load exceeds a max-load cap of 1.5x the uniform share, and otherwise leaves the threshold fixed, so the head of the load distribution is not pushed toward uniformity.

*Prediction:* Against a top-k router with a standard auxiliary balancing loss at matched active parameters: (1) the max-to-mean per-expert load ratio stays at or below 1.5 after warmup; (2) the fraction of rejected tokens (all-expert rejection) is reported and stays below 5%; (3) validation perplexity is equal or better; (4) specialization is measured as the mean Jensen-Shannon divergence between per-expert routing distributions across the labeled domains of the pretraining corpus, and this divergence is higher than the auxiliary-loss baseline. Falsified if the divergence is not higher, if max/mean exceeds 1.5 in steady state, or if the threshold trace oscillates with sustained amplitude over the last 20% of training.

**Why it survived**
- Elo 1228 after 2-0 in the tournament.
- Beat h02 (Per-token admission avoids batch coupling and has falsifiable metrics; Sinkhorn is batch-dependent and largely prior wor), h04 (Hypothesis 1 offers a distinct, testable mechanism; Hypothesis 2 is a relabeled existing bias update).
- 0 of 3 critics accepted; mean scores plausibility 2.7, novelty 2.3, testability 3.0, grounding 2.3.
- Strongest point, per the skeptic critic: The tail-only gate, which leaves experts under the cap untouched, is a clear and testable way to avoid pushing the head of the load distribution toward uniformity, and it isolates the specialization question well.

**Grounded premises**
- Threshold routing admits each token independently against the expert's threshold, which achieves load balance without auxiliary losses. (arXiv:2603.11535, 2026: "each token is independently routed to an expert if its score exceeds the expert's threshold")
- Token-choice routing to a fixed number of experts requires auxiliary losses to maintain load balance. (arXiv:2603.11535, 2026: "requiring auxiliary losses to maintain load balance")
- The auxiliary load-balancing loss exacerbates homogeneity by enforcing uniform routing at the expense of specialization. (arXiv:2601.12137, 2026: "often exacerbates homogeneity by enforcing uniform routing at the expense of specialization")
- Without auxiliary balancing, routers often converge to using only a few experts. (arXiv:2506.14038, 2025: "routers often converge to using only a few experts")
- Minimal optimal transport-based routing improves sparse MoE performance without auxiliary balancing losses. (arXiv:2511.08972, 2025: "even minimal optimal transport-based routing improves SMoE performance without requiring auxiliary balancing losses")

**Kill-test** (≈$30, ≈8 h): Inference-only swap on an open, aux-loss-trained MoE (e.g., OLMoE-1B-7B). Replace top-k with per-token, per-expert threshold admission. Calibrate each expert's threshold as an EMA of its router-score quantile on a warmup slice, then freeze the EMA update at evaluation. Apply the tail-only controller (raise threshold only when smoothed load share exceeds 1.5x uniform). Run on ~200M tokens of held-out text drawn from labeled domains (e.g., Pile subsets). In the same run, evaluate the original top-k router. Log per-expert load share over time, the all-expert rejection rate, the threshold trace, validation perplexity, and mean pairwise JSD of per-expert routing distributions across domains. Use the residual identity path for rejected tokens. Compare every metric against the unmodified baseline on identical tokens. *Dies if:* Any of: (a) steady-state max/mean per-expert load exceeds 1.5 over the last 20% of the eval stream; (b) all-expert rejection rate exceeds 5%; (c) the threshold trace shows sustained oscillation (period-2 or larger, non-decaying amplitude) over the last 20%; (d) cross-domain routing JSD is not higher than the baseline's JSD; (e) validation perplexity is worse than baseline by more than a small tolerance.

**Already done?** partially: arXiv:2603.11535 "each expert maintains an exponential moving average (EMA) threshold estimated from the global token distribution. At both training and inference, each token is independently routed to an expert if its score exceeds the expert's threshold"

## What killed the others

- **h01** Per-expert running thresholds as a loss-free balancer for top-k routing: lost to h03 (H1 is a parameter-free, cheap change with a clearer mechanism; H2 needs unresolved dropped-token and stability handling.); finished at Elo 1169.
- **h02** Sinkhorn-normalized router logits as a cheap, loss-free balancing step: lost to h01 (Per-token admission works at inference; Sinkhorn's batch coupling does not); finished at Elo 1158.
- **h04** PID feedback control of per-expert routing bias: lost to h05 (H1 is directly supported by cited threshold-routing evidence; H2's PID novelty is unsupported and close to existing meth); finished at Elo 1139.
- **h05** Per-expert threshold routing as a drop-in balancer: lost to h01 (H1's test is coherent; H2's 10% token cap conflicts with threshold admission); finished at Elo 1158.
- **h07** Per-token expert admission with a tail-only load cap and defined rejection fallback: lost to h06 (Hypothesis 1's controller is one-sided and cannot recover, while Hypothesis 2 is cheap and internally coherent); finished at Elo 1219.
- **h08** Frozen per-expert admission thresholds with residual fallback and a bounded integral controller: lost to h03 (Cheaper, parameter-free, concrete testable prediction vs. unverified controller stability and E9 overlap); finished at Elo 1215.

## Where the critics disagreed

- **h01**: methodologist revise, skeptic revise, novelty revise; split on novelty.
- **h03**: methodologist revise, skeptic reject, novelty reject.
- **h05**: methodologist revise, skeptic reject, novelty revise; split on novelty.

## Meta-review

- Recurring flaw: One-sided or sign-broken threshold updates (a term multiplied by zero) that can only ratchet thresholds in one direction, causing drift, starvation, and rising drop rates.
- Recurring flaw: Stability claims asserted without derivation (e.g., eta*g < 2 with an unmeasured slope g; EMA bound 2/(1+decay)), with nonlinear switching rules not analyzed.
- Recurring flaw: Oscillation or convergence falsifiers based on sign-change frequency that cannot detect non-convergence.
- Recurring flaw: Unspecified numerical targets: load CV thresholds, drop-rate bounds, and effect sizes or seed variance for specialization claims.
- What won: Per-token admission rules that avoid batch coupling (no shared running state across tokens) were preferred over batch-dependent schemes such as Sinkhorn balancing.
- What won: Cheap, parameter-free, drop-in changes with a concrete, testable prediction beat stateful controllers with unverified stability.
- What won: Distinct mechanisms (e.g., a max-load tail cap reframing balance as a ceiling rather than a target) beat restatements of known aux-loss-free bias balancing.

## What I didn't do, and why

- Semantic Scholar was unavailable (ProviderError: s2.search HTTP 429: {"message": "Too Many Requests. Please wait and try again or apply for a key for higher rate limits. https://www.semanticscholar.org/product/api#api-key-form", "code": "429"}), so I searched arXiv only.
- I read only titles and abstracts of the 24 papers I found. Their full-text URLs come from fetched data, and Peel never turns fetched text into a URL. Put PDFs in the reading list if you want them read in full.
- I designed kill-tests but did not run them; they need your compute and your go-ahead.
- I ran the already-published check only on the top 5; 4 lower-ranked hypotheses were not checked.
- I ran 2 tournament rounds, the configured limit, and stopped there rather than waiting for the rankings to converge.
