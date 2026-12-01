# 0005 - Confidence gate: results and audit

Date: 2026-12-01 · Phase 3 · Rule: 0004 (unchanged)

## Result (eval_runs id 14, commit c4ec696, dev split, in-sample)
- Rerank AUC 0.832, dense AUC 0.743. The AUCs differ by 0.089, but the rule picks the signal
  with the higher AUC, which is the reranker either way.
- Threshold -2.757 on the best reranker score. Abstention accuracy 6/11, false-abstain
  3/45 (6.7%).
- Wrongly answered (5): q062, q064 (near-miss), q071 (restricted for the asker), q073, q074
  (retired-version-only).
- Wrongly abstained (3): q041, q049, q050 (all paraphrase).

## Audit after seeing the scores
Criterion, fixed before inspecting chunks: a label changes only if an active chunk the asker may
read contains the specific fact the question asks for. All 8 labels stood. No question, rule or
row was changed or re-run.

## What this means
- A relevance score is not an answerability score. Questions that have a closely related chunk
  but not the asked fact (near-miss, restricted-neighbour, retired-version) score high.
  q073 (5.77) is the clearest case: the active chunk matches the question's words, but gives
  VPN-826, not the retired version's VPN-809.
- Paraphrases are penalised: q049's correct section ranked first but scored -7.56. For q041
  and q050 the gold section was not in the top 3, so those are retrieval misses.
- The gate is a cheap first filter. Overall abstention quality depends on the model's
  `can_answer: false` and citation checks, measured end to end in Step 9.
- Version-premise questions (q073, q074) cannot be solved by a score gate. They test the answer
  layer.

## Limits
- n = 11 unanswerable dev questions: one question moves abstention accuracy by about 9 points.
- The threshold lies 0.18 logits from the nearest points on both sides (-2.85 and -2.67). It
  is tuned and measured on the same questions, so treat it as a starting value. The test
  split gives the honest estimate at the end of the project.
- The labels were written by the author. Chunks were inspected by the author.

## Decision
Use -2.757 as the starting gate threshold (traceable to row 14). Do not re-tune it before the
final test-split run.


## Deviation from the brief
Migration 0006 adds `result jsonb` to `runs`. The brief's column list does not include it,but the brief's replay rule requires returning the stored result. The migration docstring records the reason.