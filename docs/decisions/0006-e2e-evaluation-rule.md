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