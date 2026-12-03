# 0006 - End-to-end evaluation: rule (written before measuring)

Date: 2026-12-03 · Phase 3 · Step 9c

## Question
With the real gate, the real retrieval stack and the real model, how often does the system
answer when it should, abstain when it should, and cite the right section?

## What is run
Every DEV question (45 answerable, 11 unanswerable) goes through the full pipeline
(`answer_question`) as the user named in `asked_by`: permission filter, hybrid retrieval, rerank,
gate at the threshold from 0005 (-2.757, not re-tuned), real Groq call, citation check.
The test split is not used. The prompt, threshold and model are frozen for the run; the commit
hash and the provider chain are recorded with it.

## Measured (each with its n, never a bare percentage)
1. Wrong answers: unanswerable questions that got an answer. Every id is listed.
2. False abstains: answerable questions that did not get an answer, split by internal reason:
   `no_relevant_context` (gate), `model_declined`, `invalid_output` (citation check).
3. Decision accuracy: (answered + correctly abstained) / all questions, degraded ones excluded.
4. Citation hit: among answered answerable questions, the share that cite at least one gold
   section; and the share whose every citation is a gold section.
5. Permission check: citations to a section the asker may not read. Expected 0. Any other
   number stops the project until explained.
6. Cost: real provider calls, tokens in and out, latency p50 and p95 per question.
Degraded questions (the provider failed) are infrastructure, not quality: they are counted
and excluded from the rates, and a run with any degraded or errored question is not recorded.
It is repeated; the answer cache makes finished questions free.

## Not measured automatically
Whether an answer's text is correct. Citation hit only shows the right section was cited.
The author reads at least 10 answered answerable questions (every fourth by id) and marks each
correct, partly correct or wrong. This is a small hand check, reported as such.

## Rules, fixed before any number was seen
1. No label, question, threshold or prompt is changed after seeing results in order to improve
   them. A prompt change afterwards is a NEW recorded run; the old row stays.
2. The 0005 audit criterion applies to any label doubt: a label changes only if an active chunk
   the asker may read holds the asked fact.
3. Query rewrite (Step 9c-2 experiment): measured only on answerable questions that abstained
   at the gate. It is built only if a throwaway experiment (rewrite by the model, then the same
   gate) rescues at least 2 of them to a gold-cited answer AND turns no unanswerable question
   into an answered one. Otherwise it is not built and the reason is recorded.
4. Reported numbers are in-sample for the gate threshold (tuned on dev) and carry that caveat.

## Known limits
- 11 unanswerable questions: one question moves a rate by about 9 points.
- The model call is temperature 0 but a provider need not be deterministic. The eval cache keeps
  a measured reply fixed until `make eval-clean`; a fresh measurement needs that command.
- One provider, one model. Results say nothing about another model.
- Labels and the corpus were written by the author, with LLM drafting for part of both.

---

## Addendum A: query-rewrite experiment (written 2026-12-03, after run id 15, before the experiment)

What run 15 showed (the facts this addendum is built on): 3 answerable dev questions were
abstained at the gate (q041, q049, q050). Note 0005 had already said why: for q041 and q050 the
gold section was not in the top 3 (retrieval misses), and for q049 the right section ranked
first but scored far below the threshold. These 3 are the only data this experiment can use.

Frozen before the run:
- Questions tried: the 3 gate false-abstains and all 11 unanswerable dev questions (the latter
  only to check that a rewrite does not turn a correct abstention into an answer).
- The rewrite replaces the question for retrieval AND reranking, so the gate sees the score
  of the rewritten query. The model still receives the ORIGINAL question to answer.
- The rewrite prompt is `REWRITE_SYSTEM` in `eval/rewrite.py`, committed with this note.
  The question text goes through the same redaction as any user-authored message.
- Rescued = an answerable question that now gets an answer AND cites at least one gold section.
  An answer that cites no gold section is reported, but is not a rescue.
- New wrong answer = an unanswerable question that run 15 abstained on and that is now answered.
- The gate threshold (-2.757) is not changed. The prompt is not changed after seeing results.
- Rule 3 applies unchanged: build only with at least 2 rescued and 0 new wrong answers.

What the experiment cannot show: with n = 3 it cannot show that rewriting works in general,
only that it does or does not help these three. If it passes, the rewrite step is built in a
later step and its benefit is validated on the test split at the end, where it may fail.
If it does not pass, rewrite is not built and the 3 false abstains stay a known limit.

Costs a rewrite would add if built (so they are not forgotten): one more provider call and
about 150 more tokens per question, about 1 s more latency, and a second place where the
user's question leaves the machine.