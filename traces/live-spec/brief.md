# Morning brief, 2026-11-29

**Goal:** Find a cheap way to raise the acceptance rate of speculative decoding draft models on code without retraining the target model.

Completed. 9 hypotheses, 20 debates, 24 papers. Cost: ₹1.76 metered of ₹5 cap.

## Top hypotheses

### 1. Retrieval-Augmented Draft Context from Local Codebase (h04)

Augmenting the draft model's context with retrieved relevant code snippets from the local codebase (via lightweight embedding search) will increase acceptance rates on repository-level code completion without retraining either model.

*Prediction:* On repository-level code completion benchmarks (e.g., CrossCodeEval, RepoBench), retrieval-augmented drafting will increase acceptance rate by 20-30% over non-retrieval drafting, with retrieval latency <10ms per step using a local FAISS index.

**Why it survived**
- Elo 1261 after 5-1 in the tournament.
- Beat h01 (H1 has a clear, testable mechanism; H2's CTC link is unexplained), h05 (Hypothesis 2 is structurally circular and cancels the speedup; Hypothesis 1 is testable and fixable), h02 (Targets a specific draft failure mode with concrete, testable setup).
- 0 of 3 critics accepted; mean scores plausibility 3.3, novelty 3.0, testability 4.0, grounding 2.7.
- Strongest point, per the skeptic critic: Repository-level benchmarks like CrossCodeEval are well suited to test whether project-specific context actually helps the draft, and the retrieval latency budget is specific.

**Grounded premises**
- Speculative decoding uses a draft model to generate candidate tokens for target model verification (arXiv:2503.03434, 2025: "generating draft tokens for target model verification")
- Existing methods face trade-off between acceptance rate and decoding speed due to limited draft model capacity (arXiv:2505.08600, 2025: "trade-off between the acceptance rate and decoding speed in downstream tasks due to the limited capacity of the draft model")
- Multi-candidate speculative decoding shows improvements in acceptance rates on multiple datasets (arXiv:2401.06706, 2024: "significant improvements in acceptance rates on multiple datasets and models")

**Kill-test** (≈$8.4, ≈4 h): Run speculative decoding on 200 functions from CrossCodeEval (Python subset) using CodeGen-350M as draft and CodeGen-2.7B as target. Compare two draft contexts: (A) standard sliding window of 512 tokens from the current file, (B) same window + top-3 retrieved chunks (128 tokens each) from the same repo via FAISS index over all repo files embedded with unixcoder-base. Measure token acceptance rate and end-to-end latency per step on a single A10G GPU. *Dies if:* Acceptance rate improvement of (B) over (A) is <5% absolute OR retrieval+embedding latency exceeds 15ms/step on A10G.

**Already done?** partially: arXiv:2503.03434 "adopts retrieval methods to enhance model-based speculative decoding"

### 2. Additive Syntax-Guided Candidate Expansion (h08)

For code generation, acceptance rate can be raised by augmenting the draft model's output with additional tokens produced by a fast, incremental syntax-guided generator that only proposes tokens forming syntactically valid continuations of the current prefix, and then verifying the combined candidate set with the target model in a single forward pass without retraining either model.

*Prediction:* On Python HumanEval with a 1.3B draft model and a 7B target model, adding up to 3 syntax-valid tokens per step to a baseline 4-token draft will increase the per-step acceptance rate (accepted tokens / verified tokens) from a measured baseline of ~0.55 to ≥0.65 while adding <0.5 ms/token overhead for the incremental parsing and candidate merging, without any target model retraining.

**Why it survived**
- Elo 1245 after 3-0 in the tournament.
- Beat h06 (H2 preserves the target distribution; H1 prunes without correction), h03 (H2 preserves exact target distribution via verification; H1's filtering risks altering outputs and rejecting accepted to), h01 (Hypothesis 2 has a coherent, testable mechanism; Hypothesis 1's CTC link is unexplained).
- 0 of 3 critics accepted; mean scores plausibility 2.3, novelty 2.3, testability 4.0, grounding 2.0.
- Strongest point, per the novelty critic: The mechanism is well motivated by code's strong local syntax, and the prediction is specific and measurable on HumanEval with a stated overhead budget, so it can be tested cleanly against a no-expansion baseline.

**Grounded premises**
- The speedup and scalability are strongly bounded by the token acceptance rate. (arXiv:2410.11744, 2024: "the speedup and scalability are strongly bounded by the token acceptance rate")
- The acceptance rate of candidate tokens receives limitations from several factors, such as the model, the dataset, and the decoding setup. (arXiv:2401.06706, 2024: "the acceptance rate of candidate tokens receives limitations from several factors, such as the model, the dataset, and the decoding setup")
- Existing methods often face a trade-off between the acceptance rate and decoding speed in downstream tasks due to the limited capacity of the draft model. (arXiv:2505.08600, 2025: "existing methods often face a trade-off between the acceptance rate and decoding speed in downstream tasks due to the limited capacity of the draft model")
- Speculative decoding uses a smaller draft model to generate speculative tokens and then uses the target LLM to verify those draft tokens. (arXiv:2402.01528, 2024: "speculative decoding uses a smaller draft model to generate speculative tokens and then uses the target LLM to verify those draft tokens")

**Kill-test** (≈$8, ≈4 h): Run speculative decoding on HumanEval (first 50 problems) with a 1.3B draft (e.g., CodeGen-1.3B) and 7B target (e.g., CodeLlama-7B) using a Tree-sitter Python incremental parser to add up to 3 syntax-valid tokens per step to the draft's 4-token candidates; measure per-step acceptance rate and parser overhead vs. baseline (no syntax tokens). *Dies if:* Per-step acceptance rate < 0.60 OR parser overhead > 0.5 ms/token averaged over 50 problems.

**Already done?** partially: arXiv:2401.06706 "This paper proposes sampling multiple candidates from a draft model and then organising them in batches for verification."

### 3. Syntax-Constrained Draft Pruning (h06)

For code generation, acceptance rate can be raised by discarding any draft token that would produce a syntactically invalid prefix (via an incremental parser) before the target model ever verifies it, effectively filtering the draft distribution without retraining either model.

*Prediction:* Adding a Tree-sitter based incremental filter to a 1.3B draft model on Python HumanEval will lift the per-step acceptance rate from ~0.55 to ≥0.70 while adding <1 ms/token overhead, without any target model retraining.

**Why it survived**
- Elo 1224 after 4-2 in the tournament.
- Beat h03 (Prefix-level incremental parsing with a concrete, testable prediction), h04 (Cheaper, testable mechanism; H2 risks lower acceptance from draft-target context mismatch), h05 (H1 negates the speedup by requiring target generation; H2 preserves the draft-verify pipeline).
- 0 of 3 critics accepted; mean scores plausibility 3.3, novelty 3.0, testability 4.3, grounding 2.0.
- Strongest point, per the novelty critic: Very specific and testable: a named parser, a named model size, a per-step acceptance threshold, and an overhead bound.

**Grounded premises**
- The speedup and scalability are strongly bounded by the token acceptance rate. (arXiv:2410.11744, 2024: "the speedup and scalability are strongly bounded by the token acceptance rate")
- The acceptance rate of candidate tokens receives limitations from several factors, such as the model, the dataset, and the decoding setup. (arXiv:2401.06706, 2024: "the acceptance rate of candidate tokens receives limitations from several factors, such as the model, the dataset, and the decoding setup")
- Existing methods often face a trade-off between the acceptance rate and decoding speed in downstream tasks due to the limited capacity of the draft model. (arXiv:2505.08600, 2025: "existing methods often face a trade-off between the acceptance rate and decoding speed in downstream tasks due to the limited capacity of the draft model")
- The draft model's capability in language modeling does not correlate strongly with its performance in speculative decoding. (arXiv:2402.01528, 2024: "the draft model's capability in language modeling does not correlate strongly with its performance in speculative decoding")

**Kill-test** (≈$8, ≈4 h): Run speculative decoding on HumanEval Python (first 50 problems) with a 1.3B draft model (e.g., CodeGen-1.3B or StableCode-1.3B) and a 7B target model (e.g., CodeLlama-7B) using a Tree-sitter Python incremental parser to filter draft tokens that produce syntactically invalid prefixes; measure per-step acceptance rate and overhead per token. *Dies if:* Per-step acceptance rate remains below 0.65 or parser overhead exceeds 2 ms/token on average across the 50 problems.

**Already done?** Not found. Closest paper: arXiv:2412.00061 (similarity 0.24).

## What killed the others

- **h01** Code-Aware Multi-Candidate Drafting with CTC Alignment: lost to h03 (H1 has a concrete, testable mechanism; H2's CTC link is unexplained); finished at Elo 1158.
- **h02** Retrieval-Augmented Multi-Candidate Drafting for Code Patterns: lost to h07 (H1 is operationally specified and falsifiable; H2 is vague); finished at Elo 1196.
- **h03** AST-Guided Draft Token Selection for Code Speculative Decoding: lost to h02 (Additive verified candidates are lossless; pre-verification filtering can cut accepted tokens and distort outputs); finished at Elo 1172.
- **h05** Verifier-Led Speculation: lost to h03 (Hypothesis 2 requires full target passes and its metric is circular; Hypothesis 1 is cheap and testable.); finished at Elo 1125.
- **h07** Prefix-Matched Retrieval-Augmented Multi-Candidate Drafting for Code: lost to h04 (H1's core retrieval rarely fires; H2's mechanism is plausible and testable); finished at Elo 1220.
- **h09** Retrieval-Augmented Multi-Candidate Drafting with Shared Context for Code Patterns: near-duplicate of h02 (same title words, overlap 0.78).

## Where the critics disagreed

- **h01**: methodologist revise, skeptic reject, novelty reject.
- **h07**: methodologist revise, skeptic revise, novelty reject.
- **h08**: methodologist reject, skeptic revise, novelty revise.

## Meta-review

- Recurring flaw: Assumes candidates that are plausible or frequent in a corpus will land in the target's high-probability set, without evidence on the specific prompt
- Recurring flaw: Static retrieval indexes (fixed n-gram lengths, top-k frequent n-grams) rarely share long prefixes with live context, so the mechanism rarely fires
- Recurring flaw: Conflates syntactic or grammatical validity with agreement with the target distribution
- Recurring flaw: Baseline acceptance rates and claimed gains (e.g., 0.40 to 0.55 to 0.65) are asserted rather than measured or sourced
- What won: Hypotheses that preserve the target's output distribution through verification (lossless by design) beat those that alter sampling without correction
- What won: Mechanisms with a concrete, cheap, falsifiable setup (specific index, specific draft failure mode, measurable acceptance delta) consistently beat vague retrieval or matching proposals
- What won: Ideas that target an identifiable information gap between draft and target context, and can be fixed by aligning what the draft sees, outperform ideas that prune candidates

## What I didn't do, and why

- I read only titles and abstracts of the 24 papers I found. Their full-text URLs come from fetched data, and Peel never turns fetched text into a URL. Put PDFs in the reading list if you want them read in full.
- I designed kill-tests but did not run them; they need your compute and your go-ahead.
- I ran the already-published check only on the top 5; 3 lower-ranked hypotheses were not checked.
- I ran 2 tournament rounds, the configured limit, and stopped there rather than waiting for the rankings to converge.
