# Tier0 — Permission-Aware IT Support Agent

Python, FastAPI, PostgreSQL with pgvector, Docker, GitHub Actions

![CI](https://github.com/user1-prajwal/tier0-it-support-agent/actions/workflows/ci.yml/badge.svg)

Tier0 answers IT-support questions from a knowledge base in which every document has an access
level, and it performs routine IT actions (unlock an account, request group access, open a
ticket) only after a policy check and, for state-changing actions, a human approval. Retrieval
applies the permission filter inside the database query, so the language model only ever sees
chunks the asking user may read. The model is treated as untrusted: it can write an answer or
propose a typed action, and code decides what happens next. It runs on free tools: local
embedding and reranking models, and a free language-model tier or a local model. Every IT
system it acts on is **simulated**.

**Status.** The system works end to end: login, cited answers, abstention, approvals, an audit
trail, a small web UI and a one-command demo. The final evaluation on the held-out test split
and the demo video are not done yet, so every number below is from the dev split.

## Architecture

```mermaid
flowchart TD
  UI["Browser pages: chat, document viewer, approvals, runs<br/>plain HTML and JavaScript, no build step"] --> MW
  subgraph APP["FastAPI app - one process"]
    MW["Request context: request ID on every log line, run and audit row"] --> AUTH
    AUTH["Auth: token check, then the user's active flag, role and groups are read from the database on every request"] --> API
    API["API routers: auth, chat, tickets, approvals, runs, documents, health"] --> ORCH
    ORCH["Orchestrator: intent routing, knowledge flow, action flow, run trace"]
    ORCH --> RET["Retrieval: permission filter inside the SQL, full-text and vector search, fusion, rerank, confidence gate"]
    ORCH --> ANS["Answer layer: prompt, JSON reply, citation check"]
    ORCH --> POL["Policy: typed plan, decide, approvals, executor, simulated IT systems"]
    ORCH --> LLM["LLM layer: privacy boundary, fallback, deadline, answer cache, fake client"]
    SWP["Background sweeper: expire approvals, recover stuck tool calls, clear expired cache rows"]
  end
  SWP --> PG
  RET --> PG[("PostgreSQL 16 with pgvector")]
  POL --> PG
  ORCH --> PG
  RET --> MODELS["Local models: bge-small embedder, MiniLM cross-encoder"]
  LLM --> PROV["LLM providers: Groq, Gemini opt-in, Ollama, OpenRouter free"]
  CLI["Ingestion command and evaluation scripts"] --> PG
  CLI --> MODELS
```

The flows, the module map and the places where the code differs from the original plan are in
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Quick start

Needs Docker, make and openssl (on Windows, use WSL2). Nothing else is installed on your machine.

```bash
git clone https://github.com/user1-prajwal/tier0-it-support-agent
cd tier0-it-support-agent
make demo
```

`make demo` creates a `.env` with random secrets (it never overwrites one), starts the database,
applies the migrations, creates the demo users, ingests the demo corpus, downloads and warms the
two local models (a few minutes the first time), and starts the app. Then open
http://localhost:8000/.

| User | Role | Can do |
| --- | --- | --- |
| alice@demo.local | employee | Ask questions, request actions for herself |
| bob@demo.local | helpdesk | Also reads `it_restricted` documents, approves account unlocks |
| carol@demo.local | security_admin | Reads `security_restricted` documents, approves group-access requests |
| dave@demo.local | hr | Reads `hr_confidential` documents |
| erin@demo.local | employee | Deactivated: login and every request are refused |

The password for all demo users is `demo-only-password` (set in `.env.example`, demo only).

**Answers need a language model.** `make demo` leaves `LLM_PROVIDER=fake`, which means no real model
is configured: the chat page then says the answer service is not configured. Login and the pages
still load, but there are no answers and no actions. For answers, put `LLM_PROVIDER=groq` and your own
`GROQ_API_KEY` in `.env`, then run `docker compose up -d`. The key stays in your `.env`, which is
git-ignored and never copied into the image.

`make smoke` checks the running stack from the outside (health, login, headers, a permission check
on one document). CI runs the tests, then `make demo` and `make smoke`.

**Try it** (with a key set):

1. As alice, ask a how-to question, for example about the VPN. The answer cites its sources; each
   citation opens the permission-checked document view.
2. As alice, ask about the offboarding checklist, which is an HR-only document. You get the same
   fixed "I couldn't find this in the documents available to you." reply, the same one a question
   with no match gets. As dave, the same question is answered with citations.
3. As alice, ask "Please unlock my account". The run waits for approval and nothing is changed.
4. As bob, open Approvals and approve it. Alice's chat shows the result. Open Runs to see every
   step of the run.

## What is simulated

Everything. The "demo workspace" has no real company, users, directory or ticketing system.

- **Users and groups:** five synthetic demo users and four groups (`everyone`, `helpdesk`,
  `security`, `hr`).
- **Documents:** 20 synthetic documents, hand-edited by the author (see "Corpus" below).
- **IT systems:** accounts, services and group memberships are three tables (`sim_accounts`,
  `sim_services`, `sim_group_memberships`). "Unlocking" an account flips a flag in that table. The
  only groups a user can request are `vpn-users`, `build-readonly` and `shared-mailbox-sales`.
- **Tickets** are rows in this project's own `tickets` table, not a real ITSM product.
- **There is no integration** with a real directory, Okta, ServiceNow or any other system, and no
  real users or production use.

Granting a simulated group does not change what Tier0 shows anyone. Document access is a separate
system (`users`, `groups`, `user_groups`, `document_acl`) that no tool can write, and a test
reads the source of the tool code to keep it that way.

## Results

Every number comes from an `eval_runs` row (id and commit given) or from a named test. All are on
the **dev split**, which the author also used to tune the gate threshold, so rates are in-sample
and optimistic. The test split has not been run. The corpus is small and synthetic, and the
questions and labels were written by the author. Full tables, paired tests and limits:
[docs/EVAL.md](docs/EVAL.md).

### Retrieval ablation (row 12, commit e3dd83b, 45 answerable questions, 20 documents, 110 chunks)

| Method | Recall@1 | Recall@5 | Recall@10 | MRR | Median latency (ms) | n |
|---|---|---|---|---|---|---|
| Dense only | 0.733 (33/45) | 1.000 (45/45) | 1.000 (45/45) | 0.838 | 20.0 | 45 |
| Full-text only | 0.622 (28/45) | 0.889 (40/45) | 0.911 (41/45) | 0.723 | 4.5 | 45 |
| Hybrid (RRF) | 0.711 (32/45) | 0.933 (42/45) | 0.956 (43/45) | 0.803 | 27.2 | 45 |
| Hybrid + rerank | 0.800 (36/45) | 0.978 (44/45) | 0.978 (44/45) | 0.863 | 1217.3 | 45 |

On this corpus no method detectably beats dense-only retrieval (paired sign tests,
`docs/decisions/0003-ablation.md`), and reranking costs about 60 times the dense-only latency.
Hybrid retrieval does beat full-text alone. These are descriptive results for a small corpus, not
a claim about retrieval quality in general.

### Permission leakage (row 17, commit a39870d)

Four users against 20 documents, hybrid search with rerank: **80 pairs, 0 leaks, 0 misses**. A
leak is a restricted chunk shown to a user who may not read it, and a miss is a readable chunk
that was not found. The same matrix runs through `POST /chat` in the test suite, with the
database changed (an ACL edit, a retired document, a removed group) after everyone has logged in.
Response timing is not measured or claimed (see the threat model).

### Answering and abstention (row 15, commit cf16399, 56 dev questions, Groq `openai/gpt-oss-20b`)

| Measure | Result |
|---|---|
| Answerable questions answered | 42 of 45 |
| False abstains (answerable, but refused) | 3 of 45: q041, q049, q050 |
| Unanswerable questions correctly refused | 9 of 11 |
| Unanswerable questions wrongly answered | 2 of 11: q073, q074 (they ask about a retired version) |
| Answered questions citing at least one correct section | 42 of 42 |
| Citations to a section the asker may not read | 0 |
| Latency per question (including the model call) | median 2.5 s, 95th percentile 4.4 s |

The confidence gate (row 14, commit c4ec696) uses the reranker score with threshold -2.757. On its
own it refused 6 of the 11 unanswerable questions, and the model's own "cannot answer" reply
caught 3 more. A hand check of 11 answers against their cited text, marked by
the author, found all 11 faithful; with n = 11 that supports "the sampled answers were faithful",
no more. A query-rewrite step was tried (row 16) and rescued 0 of 3 false abstains, so it was not
built. With 11 unanswerable questions, one question moves a rate by about 9 points.

**Not measured yet:** results on the test split, citation precision (whether every cited chunk
supports its sentence), and tool-selection accuracy as a rate. Actions are covered by automated
tests (self-approval, changed arguments, injected instructions, parallel and replayed requests,
expiry), which show the guarantees hold in those cases, not how often a model picks the right tool.

## Security model

- **Authentication.** argon2 password hashes, signed tokens with an expiry, a login limiter. The
  user's active flag, role and groups are read from the database on every request, so a removed
  group or a deactivated account takes effect on the next call.
- **Document permissions** are applied inside the retrieval SQL before ranking. Nothing is
  filtered afterwards, and no permission data is cached. The answer cache is per user and is
  emptied when a document is retired or re-ingested. A document id the user cannot read returns
  404, and every abstention is the same fixed message.
- **Actions.** The model returns a JSON plan that is validated against one schema per tool. Code
  decides: read-only tools run, low-risk writes run and are audited, state-changing tools wait for
  a different person with the right role. An approval is bound to the exact arguments and is a
  single compare-and-set. Replays and double clicks cannot run a tool twice. A tool call that
  was interrupted is marked uncertain and is never re-run.
- **Prompt injection.** Retrieved text can change the wording of an answer. It is never in the
  action-planning prompt, so it cannot cause a tool call.
- **Privacy.** Only the redacted question and permitted chunks go to an external provider, never
  the requester's identity. Providers whose terms allow training are off unless switched on.
  `LLM_LOCAL_ONLY=true` keeps everything on the machine.
- **Audit.** Decisions and actions write audit rows in the same transaction. A trigger refuses
  updates and deletes on that table.

The 27 threats, what controls each, which tests cover it and which are only partly covered or not
mitigated are listed in [docs/THREAT_MODEL.md](docs/THREAT_MODEL.md).

## Limitations and non-goals

- A learning project on a small synthetic corpus (20 documents), with labels written by the
  author. 44 of the 74 labelled questions were first drafted with an LLM, then edited by the
  author, and are marked `llm_drafted`; the documents were drafted the same way. There are no real
  users and no deployment.
- Dev-split numbers only, tuned and measured on the same questions. Treat them as "this run".
- **Questions are sent to a third-party language-model service** (Groq, when you set a key) after a
  best-effort redaction of secrets. Redaction uses patterns and will miss things; only the user's
  own words are redacted, not document text. Do not type real credentials or personal data. The
  chat page says the same.
- Response timing is not mitigated and not claimed to be independent of restricted content.
- Questions about a retired version of a document are answered from the current version without
  saying so (q073 and q074).
- One app process is assumed: rate limits and the background sweeper live in its memory.
- No admin screen: an action left in the uncertain state needs a person to resolve it directly in
  the database, and there is no endpoint to change a document's access list.
- A request for a group outside the three simulated ones is answered from the documents, not
  refused with a list of valid groups.
- The audit table is protected by a trigger, not a restricted database role; its owner could
  switch the trigger off.
- Not built, by decision or time: SSO, multi-tenancy, a document upload endpoint, OCR, real ITSM
  or directory integration, live web search, fine-tuning, and a general chatbot. Off-topic requests
  get a fixed reply.

## Tests and evaluation

```bash
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.lock && pip install -e . --no-deps
cp .env.example .env   # then replace "change-me" and the secrets, as make demo does
make up && make migrate && make seed && make ingest
make lint
make test              # runs with LLM_PROVIDER=fake: no test calls a real model
```

The tests use a deterministic hashing embedder, so they check the filtering, fusion and ordering
logic, not retrieval quality. Retrieval quality is what the evaluation measures, with the real
models:

```bash
make leakage      # the 80-pair permission matrix, records an eval_runs row
make ablation     # dense, full-text, hybrid, hybrid + rerank; records an eval_runs row
make report       # writes docs/EVAL.md from the recorded eval_runs rows
make gate         # tunes the confidence threshold on the dev split
make e2e          # full pipeline against a real provider (needs a key in .env)
```

## Corpus: sources and licences

All 20 documents in `corpus/synthetic/` are synthetic: written for this project (first drafted
with an LLM, then edited by the author) and marked `synthetic = true` in their front matter. They
describe an invented workspace, not a real company. No public or third-party documents are
included, so there are no outside texts or licences to list. The two models are downloaded from
Hugging Face on first start (`BAAI/bge-small-en-v1.5` and `Xenova/ms-marco-MiniLM-L-6-v2`); see
their model cards for their licences.

## More

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): flows, modules, differences from the plan
- [docs/THREAT_MODEL.md](docs/THREAT_MODEL.md): threats, controls, tests, known limits
- [docs/EVAL.md](docs/EVAL.md): the evaluation in full
- `docs/decisions/`: one note per decision, with the alternatives that were rejected