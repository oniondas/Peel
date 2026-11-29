# Morning brief, 2026-11-29

**Goal:** Find a cheap inference-time method that stops LLM-written literature reviews from citing papers that don't support the claim.

Completed. 8 hypotheses, 16 debates, 24 papers. Cost: ₹1.77 metered of ₹5 cap.

## Top hypotheses

### 1. Passage-Level Entailment Filter with Abstention Cuts Unsupported Citations in LLM Literature Reviews (h06)

Replacing abstract-only NLI verification with a cheap passage-level entailment check against full-text snippets, coupled with a calibrated abstention threshold that drops unsupported citations instead of re-ranking them, reduces unsupported citations in LLM-generated literature reviews more effectively than either semantic-similarity retrieval alone or abstract-level NLI filtering.

*Prediction:* On the SurveyBench literature-review benchmark (1,200 claim-citation pairs from 150 LLM-generated CS survey papers), the passage-level entailment filter with abstention will reduce unsupported citations by ≥35% (absolute) versus the same RAG pipeline with no filter, and by ≥15% versus an abstract-level NLI filter at the same precision target, with ≤45 ms median added latency per claim-citation pair (measured on T4 GPU, batch=1).

**Why it survived**
- Elo 1248 after 3-0 in the tournament.
- Beat h04 (H2's central claim rests on struck premises; H1's method is more testable and addresses abstract-level limits), h02 (H1 is fully specified and testable; H2's scorer is undefined and its premise is struck), h05 (H1's mechanism is sound and testable; H2's lexical threshold is implausible for paraphrased support).
- 0 of 3 critics accepted; mean scores plausibility 3.7, novelty 2.3, testability 3.0, grounding 2.0.
- Strongest point, per the methodologist critic: Makes specific, falsifiable quantitative predictions (absolute reduction, a relative margin over abstract-level NLI at matched precision, and a latency ceiling), and the ablation against abstract-only NLI isolates the passage-level contribution.

**Grounded premises**
- RAG systems retrieve passages based on semantic similarity and generate cited answers, but attribution accuracy remains a core challenge. (arXiv:2606.03728, 2026: "retrieve passages based on semantic similarity and provide them to a language model, which then generates cited answers")
- LLMs increasingly generate citation-backed responses in academic writing, yet citation hallucination remains a major challenge for trustworthy scientific information access. (arXiv:2405.02228, 2024: "citation hallucination remains a major challenge for trustworthy scientific information access")
- The essence of RAG in combating hallucination lies in accurately attributing claims in responses to the corresponding retrieved documents. (arXiv:2410.11217, 2024: "essence of RAG in combating the hallucination issue lies in accurately attributing claims in responses to the corresponding retrieved documents")
- Automated citation verification at submission has been proposed as an implementable solution to prevent fabricated citations from becoming normalized. (arXiv:2602.05930, 2026: "mandatory automated citation verification at submission as an implementable solution to prevent fabricated citations")
- ~~Grounding model outputs in fine-grained supporting quotes improves citation quality and enables fine-grained verification.~~ struck: quote is not in the cited sentence

**Kill-test** (≈$8, ≈4 h): Run the full RAG pipeline on a random subset of 20 papers (≈160 claim–citation pairs) from SurveyBench under three conditions: (A) no filter, (B) abstract-level NLI filter (DeBERTa-v3-small-MNLI on abstracts only, same 0.65 threshold), (C) passage-level entailment filter with abstention as described. For each condition, measure the fraction of unsupported citations (human-annotated or using SurveyBench gold labels). *Dies if:* Condition C does not reduce unsupported citations by ≥15 percentage points absolute over condition B (i.e., the passage-level filter with abstention fails to beat abstract-level NLI by the claimed margin).

**Already done?** Not found. Closest paper: arXiv:2410.11217 (similarity 0.14).

### 2. Claim-Level Entailment Filter with Passage Retrieval for Literature Reviews (h07)

Insert a lightweight, per-claim entailment verifier between retrieval and generation that scores each (claim, retrieved passage) pair with a single forward pass of a small NLI model, then drops citations whose passages do not entail the claim, and optionally triggers a targeted re-retrieve for dropped claims.

*Prediction:* On LitReview-Bench, the entailment filter will reduce unsupported citations by ≥35% relative to the baseline while adding <200 ms latency per generated paragraph, and will outperform a plain NLI verifier without re-retrieve by ≥8% UCR reduction.

**Why it survived**
- Elo 1247 after 3-0 in the tournament.
- Beat h04 (H1 relies on a struck, unsupported premise; H2 is grounded and testable despite fixable flaws), h02 (Concrete, testable mechanism vs. vague score and struck premise), h08 (H1 relies on a struck premise and an annotation-heavy calibration that undercuts 'cheap').
- 0 of 3 critics accepted; mean scores plausibility 3.3, novelty 2.0, testability 2.3, grounding 2.0.
- Strongest point, per the methodologist critic: Includes a clear ablation (with vs. without the re-retrieve step) and an explicit latency budget per paragraph, so the marginal value of the second-pass retrieval is directly testable.

**Grounded premises**
- LLMs increasingly generate citation-backed responses in academic writing but citation hallucination remains a major challenge (arXiv:2607.22693, 2026: "Large language models are increasingly used in academic writing, including for reference generation, raising concerns about hallucinated and unreliable citations.")
- Fabricated citations evade expert peer review and appear in published papers (arXiv:2602.05930, 2026: "Despite review by 3-5 expert researchers per paper, these fabricated citations evaded detection, appearing in 53 published papers")
- Scientific citation graphs in AI surveys exhibit link rot at scale (arXiv:2601.17431, 2026: "The scientific citation graph in AI survey literature exhibits "link rot" at scale.")
- Citation hallucination is a major challenge for trustworthy scientific information access (arXiv:2405.02228, 2024: "citation hallucination remains a major challenge for trustworthy scientific information access.")

**Already done?** partially: arXiv:2410.11217 "we propose a Generate-then-Refine method that completes relevant citations and removes irrelevant ones without altering the response text"

### 3. Semantic Similarity Retrieval Actively Harms Citation Support (h04)

Semantic-similarity retrieval in RAG systems preferentially surfaces papers that are topically related but do not support the specific claim, so a cheap inference-time entailment filter between the claim and the cited abstract will cut unsupported citations more effectively than improving retrieval.

*Prediction:* On a benchmark of LLM-generated literature reviews, adding an entailment threshold (e.g., p(entailment) > 0.7) between each claim sentence and its cited paper's abstract will reduce unsupported citations by ≥30% with <2% latency overhead versus the same RAG pipeline without the filter.

**Why it survived**
- Elo 1215 after 3-2 in the tournament.
- Beat h01 (H2 tests claim support directly; H1 proxies it with citation count), h02 (Concrete, testable NLI filter versus underspecified scorer with implausible latency), h05 (H2 tests support directly; H1's threshold is implausible).
- 2 of 3 critics accepted; mean scores plausibility 4.0, novelty 2.7, testability 5.0, grounding 3.0.
- Strongest point, per the methodologist critic: It is the most testable of the set: a single entailment threshold (p > 0.7), a named model, a fixed A/B against the same pipeline, and explicit targets for reduction (at least 30%) and latency (under 2%).

**Grounded premises**
- RAG has become a powerful and widely used approach for improving large language models by grounding generation in retrieved evidence. (arXiv:2605.14192, 2026: "RAG has become a powerful and widely used approach for improving large language models by grounding generation in retrieved evidence.")
- Retrieval-augmented generation systems for legal question answering typically retrieve passages based on semantic similarity and provide them to a language model, which then generates cited answers. (arXiv:2606.03728, 2026: "retrieve passages based on semantic similarity and provide them to a language model, which then generates cited answers.")
- The essence of RAG in combating the hallucination issue lies in accurately attributing claims in responses to the corresponding retrieved documents. (arXiv:2410.11217, 2024: "The essence of RAG in combating the hallucination issue lies in accurately attributing claims in responses to the corresponding retrieved documents.")
- ~~The effect is strongest when fabricated citations accompany true claims, raising hallucination rates by 3 to 22 percentage points and reaching 35 to 77% in the general knowledge domain.~~ struck: quote is not in the cited sentence

**Kill-test** (≈$3.2, ≈2 h): Take 200 claim-citation pairs from the LLM-AGGREFACT benchmark (or similar open citation-faithfulness dataset) where each pair has a human label 'supported'/'unsupported'. Run DeBERTa-v3-small MNLI to score entailment(abstract → claim). Sweep threshold 0.5-0.9, compute precision/recall for 'unsupported' detection. Compare unsupported-citation rate at threshold 0.7 vs. no filter. *Dies if:* At p(entailment)>0.7 the unsupported-citation rate drops <30% relative OR latency overhead exceeds 2% (measured end-to-end on CPU).

**Already done?** Not found. Closest paper: arXiv:2603.03299 (similarity 0.16).

## What killed the others

- **h01** Citation-Count Weighted Retrieval to Suppress Low-Prevalence Hallucinations: lost to h04 (H2 tests claim support directly; H1 proxies it with citation count); finished at Elo 1183.
- **h02** Attribution-Lens Re-Ranking at Inference Time: lost to h07 (Concrete, testable mechanism vs. vague score and struck premise); finished at Elo 1170.
- **h03** Inference-Time Shapley Attribution Filtering: lost to h01 (H1 fails the cheap-cost requirement and has struck premises; H2 is cheap, testable, and unstruck); finished at Elo 1154.
- **h05** Abstract-Level Keyword Overlap Outperforms Complex Attribution for Citation Verification: lost to h02 (Entailment-based support filter is sound; lexical overlap rewards topicality and fails on paraphrase); finished at Elo 1199.
- **h08** Passage-Level Entailment Verification with Calibrated Abstention for Literature Review Citations: lost to h05 (Cheapness fits the goal; Hypothesis 2 has a struck premise and needs costly annotation); finished at Elo 1184.

## Where the critics disagreed

- **h04**: methodologist accept, skeptic accept, novelty revise.
- **h05**: methodologist revise, skeptic revise, novelty reject.
- **h08**: methodologist revise, skeptic revise, novelty reject.

## Meta-review


## What I didn't do, and why

- Semantic Scholar was unavailable (ProviderError: s2.search HTTP 429: {"message": "Too Many Requests. Please wait and try again or apply for a key for higher rate limits. https://www.semanticscholar.org/product/api#api-key-form", "code": "429"}), so I searched arXiv only.
- No kill-test for h07 (ValueError).
- I read only titles and abstracts of the 24 papers I found. Their full-text URLs come from fetched data, and Peel never turns fetched text into a URL. Put PDFs in the reading list if you want them read in full.
- I designed kill-tests but did not run them; they need your compute and your go-ahead.
- I struck 5 premises that did not match the cited sentence, instead of letting them stand.
- I ran the already-published check only on the top 5; 3 lower-ranked hypotheses were not checked.
- I ran 2 tournament rounds, the configured limit, and stopped there rather than waiting for the rankings to converge.
