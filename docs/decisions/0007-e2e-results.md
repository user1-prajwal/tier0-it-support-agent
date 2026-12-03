# 0007 - End-to-end results and the query-rewrite experiment

Date: 2026-12-03 · Phase 3 · Step 9c · Rule: 0006 (unchanged, nothing was tuned after seeing results)

Every number below was printed by a command the author ran (`make e2e`, `make rewrite-exp`,
`make review`) and is stored in `eval_runs`. Figures marked "derived" are arithmetic on those
counts. All of it is on the DEV split, and the gate threshold was tuned on the same questions, so
every rate is in-sample and optimistic (0006, rule 4).

## Run 15: full pipeline, real provider (commit cf16399)
Provider: Groq `openai/gpt-oss-20b` (trust class `external`). Gate: -2.757, from 0005.
Answerable n = 45, unanswerable n = 11, degraded 0, errors 0.

| Measure | Result |
|---|---|
| Answered (answerable) | 42 of 45 |
| False abstains | 3 of 45 = 6.7%: q041, q049, q050, all at the gate (`no_relevant_context`) |
| Correct abstains (unanswerable) | 9 of 11 = 81.8% (derived) |
| Wrong answers | 2 of 11 = 18.2%: q073, q074 |
| Decision accuracy | 51 of 56 = 91.1% |
| Citation hit (answered, answerable) | 42 of 42 cite at least one gold section |
| Every citation is gold | 29 of 42 = 69.0% (13 answers also cite a non-gold section) |
| Citations to a section the asker may not read | 0 |
| Cost | 48 provider calls, 39,880 tokens in, 5,892 out |
| Latency per question | p50 2,528 ms, p95 4,370 ms |

Where the 11 unanswerable questions were stopped: the gate stopped 6 (q061, q063, q067, q068,
q069, q070) and the model's `can_answer: false` stopped 3 (q062, q064, q071). Note 0005 had
measured the gate alone at 6/11 (5 leaked through). The model caught 3 of those 5, so the answer
layer is doing real work and the gate alone would not have been enough.

q053 needed 2 provider calls (the one regeneration after an invalid reply). Everything else used
one call or none.

## Two wrong answers: version-premise questions
q073 and q074 ask about a RETIRED version of a document. Retired chunks are excluded by design,
so the model only saw the current document and answered from it. q073 returned the current
document's code (VPN-826), not the retired one's (VPN-809). q074 gave the current document's
wait time, where the retired version gave none. Neither answer is invented: each is faithful to
the chunk it cites, and wrong for the question. Nothing in the reply tells the user it describes
the current version.

Decision: not tuned (0006 rule 1). It is a known limit. Candidates for later, each to be
validated on the test split and not on these two questions: a prompt rule to decline when the
question names a version the context does not contain, or showing the document status in the
answer.

## Hand check (author-marked, n = 11)
Sample rule from 0006: every fourth answered answerable question by id, giving q001, q005, q011,
q015, q021, q028, q033, q040, q046, q053, q059. The author read each answer next to the full text
of every chunk it cited (`make review`) and marked all 11 correct. None invented, none distorted.

What this does and does not show:
- It supports "the answers I sampled are faithful to their citations". It is 11 of the 42
  answered questions, so 31 were not read.
- With 11 of 11 correct, a one-sided 95% lower bound on the true correct rate is about 76%
  (derived: 0.05^(1/11)). That is the honest statement of what n = 11 can support.
- The author wrote the corpus and the labels and did the marking. It is not independent.
- A first version of the review script showed only the first chunk of each cited section and made
  four correct answers look unsupported (q005, q015, q021, q053). The script was fixed to print
  every cited chunk, and the marks above were made with the fixed version.

## Extra citations: not measured yet
13 answers cite a section beyond the gold one. 8 stay inside the gold document (q007, q016, q017,
q025, q030, q053, q056, q060) and 5 cite another document (q010, q014, q015, q019, q054).
Whether those extra chunks support the claims is NOT known. Citation precision (hand-labelled on
30 to 40 questions, BRIEF section 9) is a Phase 6 task and has to be pre-registered before it is
measured. Until then "every citation gold" is a proxy, not precision.

## Run 16: query-rewrite experiment (decision 0006, addendum A)
Tried the 3 gate false-abstains and all 11 unanswerable questions with a model rewrite and the
same gate.

- Rescued: 0 of 3. The best score moved from -4.92 to -6.49 (q041), -7.56 to -5.17 (q049) and
  -7.21 to -5.78 (q050), and all three stayed below -2.757.
- New wrong answers: 0. But q061 and q063 newly passed the gate (the model then declined both),
  so a rewrite would have moved work from the gate to the model.
- q041's rewrite dropped the "what details should I give support" half of the question.
- Rule 3 of 0006: build only with at least 2 rescued and 0 new wrong answers.
  Result: **DO NOT BUILD.** Query rewrite is not part of the pipeline. The brief's rewrite step
  is a recorded deviation, with the experiment as the reason.
- n = 3. This says rewrite did not help these three. It does not say rewrite never helps.

## What stays as it is
- Gate threshold -2.757, the prompt, the model and the labels: unchanged.
- The three paraphrase false-abstains stay a known limit. For q041 and q050 the gold section was
  not in the top 3 (a retrieval miss), and q049's right section ranked first but scored -7.56.
- No test-split number exists. It is run once at the end of the project.

## Limits
- 11 unanswerable questions: one question moves a rate by about 9 points. Exact 95% intervals
  (derived, in-sample, so they understate the real uncertainty): correct abstention 9 of 11 is
  48% to 98%, and false abstain 3 of 45 is 1.4% to 18%. Both are wide. Read the point values as
  "this run", not as a stable rate.
- One provider, one model. Free-tier results say nothing about another model.
- Answers are cached per user in the `eval` namespace. A fresh measurement needs `make eval-clean`
  first, and run 15 was a fresh one (0 answers from the cache).
- A secret inside a corpus document would reach an external provider unredacted, because only the
  user's own words are redacted (see the Phase 3 note).

## Reproduce
`make eval-clean`, then `make e2e` (needs the provider key in `.env`, pauses 15 s after each real
call to stay under the per-minute token limit). `make review` prints the answers and cited text.