# Morning brief, 2026-11-29

**Goal:** Find a training-time change to sparse autoencoders on LLM activations that reduces feature absorption without hurting reconstruction.

Completed. 9 hypotheses, 19 debates, 15 papers. Cost: ₹0.00 metered of ₹5 cap; subscription usage ≈ ₹67.66 API-equivalent.

## Top hypotheses

### 1. Competitive exclusion penalty on co-firing latent decoders (h03)

Absorption happens because a child latent's decoder keeps a component along its parent's direction whenever the two co-fire. Adding a training penalty that pushes each child decoder into the orthogonal complement of its frequently co-firing parents, weighted by empirical co-activation, should reduce absorption while leaving reconstruction nearly unchanged.

*Prediction:* On a synthetic dataset with planted parent-child hierarchies at controlled co-occurrence rates, the penalized SAE shows a lower absorption score than a matched baseline at equal L0. Its reconstruction MSE stays within 2% of the baseline. The reduction in absorption should grow with co-occurrence rate, and the effect should vanish when co-occurrence is zero.

**Why it survived**
- Elo 1256 after 5-1 in the tournament.
- Beat h01 (Specific falsifiable mechanism with dose-response test vs. restated, underspecified prior method), h02 (Novelty and falsifiable dose-response test), h05 (Novelty and falsifiable design vs near-duplicate).
- 1 of 3 critics accepted; mean scores plausibility 3.0, novelty 3.7, testability 5.0, grounding 2.0.
- Strongest point, per the methodologist critic: The strongest test design of the set. It uses synthetic planted hierarchies with controlled co-occurrence, predicts a dose-response with co-occurrence, and a null at zero co-occurrence. This falsifies the idea cleanly.

**Grounded premises**
- Absorption may depend on how often parent and child features co-occur in the training data. (file:notes-absorption, n.d.: "does absorption depend on how often parent and child co-occur in the training data")
- Matryoshka training, which imposes nested structure during training, reduced feature absorption. (arXiv:2503.17547, 2025: "more disentangled concept representations, and reduced feature absorption")
- Parent sets are treated as hypotheses that the training signal can select, so parent-child structure can be part of the training objective. (arXiv:2609.36294, 2026: "lets evidence select zero, one, or multiple parents")

**Kill-test** (≈$0, ≈4 h): Build a synthetic planted-hierarchy dataset: sample parent latents with sparse activity, then child latents that fire only when their parent fires, at co-occurrence rates P(child|parent) in {0, 0.25, 0.5, 0.9}. Mix in dense noise dimensions. Train two tiny ReLU/TopK SAEs per setting with the same width, optimizer, data stream and seeds (3 seeds): a baseline and a version with the competitive-exclusion penalty, lambda * sum over co-firing (child, parent) pairs of ||W_dec_child^T W_dec_parent||^2, with co-firing weights estimated from a warm-up pass. Sweep lambda so each penalized run is matched to its baseline on L0 (within 5%). Score absorption with the open SAEBench/Chanin-style absorption metric against the planted ground truth, and report reconstruction MSE and L0 for every run. Use only the toy data, no LLM activations. *Dies if:* Across the 3 seeds at matched L0, the penalized SAE's absorption reduction (baseline minus penalized) has a 95% CI that includes zero or is negative at every co-occurrence level, OR its reconstruction MSE exceeds the baseline by more than 2%, OR the reduction does not increase monotonically with co-occurrence rate, OR a clear reduction appears at co-occurrence 0 (which would mean the gain comes from something other than co-firing competition).

**Already done?** Not found. Closest paper: arXiv:2409.14507 (similarity 0.10).

### 2. Parent-firing hinge on co-activated latents to counter absorption (h07)

Add an encoder-side hinge to SAE training that raises a parent latent's pre-activation on inputs where its child latent is active. Apply it only to (parent, child) pairs whose empirical conditional co-firing exceeds a random-pair control with matched marginal frequencies. At matched L0, width, MSE and training budget, absorption should fall in proportion to the hinge weight and to co-occurrence strength. The decoder is left unchanged.

*Prediction:* Setup: planted parent-child hierarchies at co-occurrence rho in {0, 0.1, 0.3, 0.6}, plus one residual-stream layer of a mid-size LLM; width 16384; fixed 200M-token budget; 3 seeds; matched L0 within 2%; reconstruction MSE within 2% of a standard SAE baseline and a Matryoshka SAE at matched L0. Metric: probe-based absorption score following the protocol in the absorption study. Graded predictions: (1) absorption drops by at least 0.02 per 0.1 step in rho at lambda = 0.1; (2) the drop is monotone in lambda across {0.01, 0.03, 0.1}; (3) at rho = 0 the absolute change is at most 0.01; (4) the random-pair control changes absorption by at most 0.01 at every rho. Falsified if the reduction at rho = 0.6 is under 0.03 at matched L0, if the random-pair control matches the co-firing condition, or if reverse-redundancy rises above the baseline by more than 0.02.

**Why it survived**
- Elo 1249 after 3-0 in the tournament.
- Beat h03 (Targets encoder under-firing with controls and falsifiers), h06 (Testable, controlled mechanism-targeted design vs. restated prior work), h01 (Specified mechanism with controls and falsifiability).
- 0 of 3 critics accepted; mean scores plausibility 3.0, novelty 2.7, testability 4.7, grounding 3.3.
- Strongest point, per the methodologist critic: Most cleanly falsifiable of the three: planted hierarchies at graded rho, a lambda sweep, a random-pair control with matched marginals, explicit falsification thresholds, and reverse redundancy tracked as a second metric.

**Grounded premises**
- Whether absorption depends on parent-child co-occurrence is an open question, so the co-firing condition is the variable to test. (file:notes-absorption, n.d.: "does absorption depend on how often parent and child co-occur in the training data")
- Absorption is an established pathology of standard SAEs, so it is a valid target metric. (arXiv:2606.29341, 2026: "standard SAEs suffer from scaling pathologies including feature splitting, feature absorption, and feature composition")
- Prior Matryoshka SAE work reports superior performance on sparse probing and erasure tasks, so a Matryoshka SAE must be included as a baseline at matched L0. (arXiv:2503.17547, 2025: "find superior performance on sparse probing and targeted concept erasure tasks")
- Multi-parent tree SAEs already let evidence select parents, so this proposal does not claim parent selection as its novelty. (arXiv:2609.36294, 2026: "lets evidence select zero, one, or multiple parents")

**Kill-test** (≈$0, ≈4 h): Run the planted-hierarchy arm only, on synthetic data where ground-truth parent and child directions are known, so absorption can be measured exactly without the probe protocol. Generate a 64-dim activation stream with planted parent-child pairs at rho in {0, 0.6} (drop 0.1 and 0.3 for the cheap version), plus matched-marginal random-pair controls. Train a 4096-width ReLU SAE, a Matryoshka SAE, and the hinge SAE at lambda=0.1, with L1 retuned so L0 matches within 2%. Use 3 seeds and about 20M synthetic tokens, with the parent pre-activation margin set to the 25th percentile of active samples and pairs selected on a separate held-out split. Record absorption, reconstruction MSE, L0, and reverse redundancy (parent over-firing). Skip the LLM layer until this arm shows an effect. *Dies if:* At matched L0 (within 2%), the absorption reduction at rho=0.6 is under 0.03 relative to the plain SAE, OR the random-pair control achieves a reduction within 0.01 of the co-firing condition at rho=0.6, OR reverse redundancy exceeds the baseline by more than 0.02, OR MSE rises more than 2% at matched L0.

**Already done?** Not found. Closest paper: arXiv:2512.24975 (similarity 0.14).

### 3. Child-conditioned parent recall penalty for feature absorption (h09)

Add a training-time penalty that targets the encoder side of absorption. For each parent-child pair whose co-activation rate is estimated from a held-out slice of the training stream, penalize the parent's encoder pre-activation falling below a fixed margin on tokens where the child is active. The penalty is a hinge, scaled by the empirical co-activation rate and a weight λ, and the decoder is left unconstrained. Matched baselines are a standard SAE with the same width, L0, and training tokens, plus two controls: a random-pair penalty with the same number of pairs and weight, and a co-activation-shuffled penalty that keeps marginal rates but breaks conditional structure.

*Prediction:* At matched L0 (within ±2%), width, and training tokens, absorption rate on a probe set of parent-child pairs falls monotonically as λ increases over a sweep such as {0, 0.1, 0.3, 1.0}, and the reduction is larger for pairs with higher held-out co-activation rate. Reconstruction MSE stays within 3% of the baseline at the best λ. Random-pair and shuffled-co-activation controls at the same λ show less than one-third of the absorption reduction seen with true pairs. The effect is absent for pairs with zero co-activation. If absorption falls only when L0 falls or the parent count rises, the hypothesis is rejected.

**Why it survived**
- Elo 1243 after 3-0 in the tournament.
- Beat h08 (Coherent hinge mechanism and fully supported premises versus ill-defined penalty and struck premises), h05 (Novel, testable mechanism with controls vs. restated prior work), h02 (Novel, testable mechanism with controls versus restated Matryoshka).
- 0 of 3 critics accepted; mean scores plausibility 3.0, novelty 2.0, testability 3.3, grounding 3.0.
- Strongest point, per the novelty critic: The shuffled-co-activation control, which keeps marginals but breaks conditional structure, together with the zero-co-activation null prediction, separates co-firing structure from generic extra-gradient effects.

**Grounded premises**
- The open question is whether absorption depends on parent-child co-occurrence frequency in the training data, which is the premise the penalty's strength grading relies on. (file:notes-absorption, n.d.: "does absorption depend on how often parent and child co-occur in the training data")
- Standard SAEs are known to exhibit feature absorption as one of their pathologies, so absorption is the failure mode the penalty targets. (arXiv:2606.29341, 2026: "standard SAEs suffer from scaling pathologies including feature splitting")
- Existing structured SAEs impose single-parent trees or forests, so the penalty is defined on the baseline parent relation without changing the structure. (arXiv:2609.36294, 2026: "existing structured SAEs impose single-parent trees or forests")
- SAEs aim to decompose LLM activation space into human-interpretable latent directions, which is the representation whose parent-child recall the penalty affects. (arXiv:2409.14507, 2024: "aim to decompose the activation space of large language models")

**Kill-test** (≈$25, ≈8 h): Using a small open model (GPT-2 small) and cached residual-stream activations from an open web text corpus, train a 4-8k-width ReLU/TopK SAE baseline plus runs at lambda in {0.1, 0.3, 1.0} with the child-conditioned parent-recall hinge. Use held-out co-activation rates to select about 200 parent-child pairs, and add random-pair and co-activation-shuffled controls with the same pair count and weight. Pin L0 to within 2% by tuning the sparsity coefficient per run, and use 2 seeds. Measure absorption on a probe set using the existing SAEBench/feature-absorption probe protocol, and report reconstruction MSE and L0 for every run. Use the same token budget for every run. *Dies if:* Any of these holds at matched L0 (within 2%) and width: absorption on true pairs does not fall monotonically with lambda across the sweep; the true-pair absorption reduction is not more than 3x the reduction from the random-pair and shuffled controls at the best lambda; reconstruction MSE at the best lambda rises more than 3% over baseline; or the reduction disappears once L0 is matched or the effect is explained by extra gradient magnitude alone (the random-pair control shows it).

**Already done?** Not found. Closest paper: arXiv:2609.36294 (similarity 0.17).

## What killed the others

- **h01** Multi-parent feature graphs during training to cut absorption: already published: arXiv:2609.36294 "When Trees Are Not Enough: Learning Mixed-Topology Feature Graphs with Adaptive Graph Sparse Autoencoders".
- **h02** Ordered nested training to reduce absorption without losing reconstruction: lost to h01 (Novelty and targeted testable prediction); finished at Elo 1159.
- **h04** Adversarial parent-invariance for child latents: lost to h02 (Coherent and grounded vs internally contradictory); finished at Elo 1150.
- **h05** Strict ordering of latents removes absorption at no reconstruction cost: lost to h01 (Novelty and a specific testable comparison versus a near-duplicate); finished at Elo 1188.
- **h06** Multi-parent structure as a training-time constraint instead of a tree: lost to h01 (Sharper prediction and absorption grounding); finished at Elo 1171.
- **h08** Parent-suppression penalty under child activity, with a co-occurrence dose-response: lost to h09 (Coherent hinge mechanism and fully supported premises versus ill-defined penalty and struck premises); finished at Elo 1187.

## Where the critics disagreed

- **h02**: methodologist revise, skeptic revise, novelty reject.
- **h03**: methodologist accept, skeptic revise, novelty revise.
- **h04**: methodologist revise, skeptic reject, novelty revise.
- **h05**: methodologist revise, skeptic revise, novelty reject.
- **h06**: methodologist revise, skeptic revise, novelty reject.

## Meta-review

- Recurring flaw: Confounding with L0: hinge or recall terms that raise parent firing inflate L0, and retuning the sparsity coefficient to hold L0 (e.g. within 2%) can produce the absorption drop by itself. Reviewers flagged this on h07 and h09.
- Recurring flaw: Pair selection circularity: pairs are chosen using the SAE's own learned child latent, and conditioning on child co-firing can miss exactly the absorbed pairs, where the parent fails to fire.
- Recurring flaw: Under-specified mechanisms: undefined reference activations (the 'child's encoder row removed' in h08), unspecified margins, and unclear differentiation (h08, h09).
- Recurring flaw: Arbitrary thresholds with no baseline variance, seed counts or effect sizes (0.02 per 0.1 rho, 'one-third', 'monotonically', rho >= 0.5).
- What won: Hypotheses with a coherent, implementable mechanism, where it is clear what is computed and differentiated, beat ill-defined ones (h03 > h08, h09 > h08).
- What won: Fully supported premises: hypotheses with struck or uncited premises lose to those whose premises are all backed by citations.
- What won: Explicit controls and falsifiers (shuffled-pair control, dose-response across lambda, reject-if conditions) are repeatedly cited as the decisive factor (h07 > h03, h07 > h06, h07 > h01).

## What I didn't do, and why

- Semantic Scholar was unavailable (ConnectError: [Errno -2] Name or service not known), so I searched arXiv only.
- I read only titles and abstracts of the 14 papers I found. Their full-text URLs come from fetched data, and Peel never turns fetched text into a URL. Put PDFs in the reading list if you want them read in full.
- I designed kill-tests but did not run them; they need your compute and your go-ahead.
- I struck 2 premises that did not match the cited sentence, instead of letting them stand.
- I ran the already-published check only on the top 5; 3 lower-ranked hypotheses were not checked.
- I ran 2 tournament rounds, the configured limit, and stopped there rather than waiting for the rankings to converge.
- I removed 4 hidden or non-content payloads from sources before any model saw them (see the trace).

*Learned from 1 earlier veto(es): Larger dictionaries or a higher L1 coefficient remove absorption.*
