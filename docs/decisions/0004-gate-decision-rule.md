# 0004 - Confidence gate: decision rule (written before measuring)

Date: 2026-11-29 · Phase 3

## Question
Which signal decides "answer or abstain", and what threshold?

## Signals compared (dev split only)
A. Best reranker score among the final kept chunks (higher = more confident).
B. Best dense cosine distance among permitted chunks, negated (higher = more confident).
No retrieved chunk = no score = always abstain.

## Rules, fixed before any number was seen
1. Signal: the one with the higher AUC (answerable vs unanswerable) on dev. If the two AUCs
   differ by less than 0.05, use A, because it is already computed in the pipeline and needs
   no extra query.
2. Threshold: eval/gate_tuning.choose_threshold with a false-abstain budget of 10% of
   answerable dev questions.
3. Reported numbers are in-sample (tuned and measured on the same dev questions) and carry
   their n. They are optimistic and say so.
4. The test split is not used in Phase 3.

## Known limits
Unanswerable dev questions are few (about 10), so abstention accuracy moves in steps of about
10 points per question. Labels are written by the author.