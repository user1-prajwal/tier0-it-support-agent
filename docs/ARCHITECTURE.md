# Architecture

Tier0 is one FastAPI process, one PostgreSQL 16 database (with the pgvector extension) and two
local models. There is no queue, no cache server and no second service. Everything it acts on
(accounts, groups, services) is **simulated**: see `README.md`, section "What is simulated".

This page describes what the repository contains today. The original plan is the build brief (it is
not stored in this repository); where the code differs from the plan, the last section says so.

## The picture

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

Three controls decide what a user can do, and none of them is the model:

| Question | Decided by | Where |
| --- | --- | --- |
| Who is this, and are they still allowed in? | The token, then a database read on every request | `app/auth/` |
| Which documents may they read? | An `EXISTS` on `document_acl` **inside** the search SQL, before ranking | `app/retrieval/search.py` |
| May they run this tool, and does a person have to approve it? | `decide()`, a pure function of the user, the registry and the arguments | `app/policy/engine.py` |

The model only writes words (an answer) or a proposal (a typed plan). It never sees who is
asking, and a plan is checked by code before anything happens.

## What happens to one question

`POST /chat` needs an `Idempotency-Key` header. The same key and body from the same user returns the
stored run and makes no new run, no new model call and no new action.

**Knowledge question** (`app/orchestrator/runner.py`)

1. A run row is created (or the existing one is returned).
2. `intent.py` sorts the question: cheap rules first, one small model call only when the rules cannot
   tell. If the router is unsure or broken, the answer is "knowledge", the read-only flow.
3. `retrieve()` embeds the question locally, runs the full-text and vector searches (both limited to
   the groups the user holds), fuses them with reciprocal rank fusion, reranks the top 20 and keeps 5.
4. The confidence gate compares the best rerank score with a threshold tuned on the dev split. Below
   it, the run ends with one fixed abstention message and no answer call is made.
5. One model call gets only those chunks. The reply must be JSON. `citations.py` checks the citation
   numbers (no model involved); one regenerate, then abstain.
6. Every step is written to `run_steps`. If every provider fails or the deadline passes, the reply is
   the retrieved citations with a note that no generated answer is available (degraded mode).

**Action request** (`app/orchestrator/actions.py`)

1. `planner.py` makes one model call that sees the question and the tool schemas only: no user, no
   retrieved text. The reply is parsed into a typed plan (`app/policy/plans.py`).
2. `resolve_plan` replaces `self` with the signed-in user and refuses a name the user never typed.
3. `decide()` returns `ALLOW`, `NEEDS_APPROVAL(role)` or `DENY(reason)`.
4. `ALLOW`: the executor runs the tool and the run finishes. `DENY`: an audit row, a fixed sentence.
   `NEEDS_APPROVAL`: an approval row is stored, the run waits in `AWAITING_APPROVAL`, nothing runs.
5. An approver (a different person with the required role) calls `POST /approvals/{id}/decision`.
   `app/policy/approvals.py` runs the decision-time checks and a single compare-and-set; approving runs
   the tool once, rejecting or deciding too late runs nothing.

A plan that names no tool falls back to the knowledge flow. A crash anywhere is recorded as a `FAILED`
run and re-raised, so no run is left saying `RUNNING`.

Run statuses are `RUNNING`, `AWAITING_APPROVAL`, `SUCCEEDED`, `FAILED` and `ABSTAINED`. A run also
stores a short `outcome` such as `answered`, `action_denied`, `approval_rejected`, `approval_expired`,
`execution_uncertain` or `provider_unavailable`.

## Module map

| Package or file | What it does | What it must not do |
| --- | --- | --- |
| `app/main.py`, `app/config.py` | Builds the app, routes, middleware and the sweeper's start and stop. Reads settings from the environment | Hold a secret in code |
| `app/api/` | One router per area: `auth.py`, `chat.py`, `tickets.py`, `approvals.py`, `runs.py`, `documents.py`, `health.py`. `http.py` holds what they share | Decide permissions that belong to retrieval or policy |
| `app/auth/` | `passwords.py` (argon2), `tokens.py` (JWT), `deps.py` (the current-user dependency), `ratelimit.py` (in-memory failure and request limiters) | Trust a role or user id from a request body |
| `app/orchestrator/` | `handle.py` picks the flow, `runner.py` is the knowledge flow and the run trace, `actions.py` is the action flow, `intent.py`, `planner.py`, `wiring.py` (settings to a working pipeline) | Contain retrieval or prompt logic |
| `app/retrieval/` | `chunker.py`, `embedder.py`, `search.py` (both arms and the hybrid), `fusion.py`, `rerank.py`, `retrieve.py`, `gate.py` | Return a chunk the user's groups cannot read, or call an LLM |
| `app/answer/` | `generate.py` builds the prompt and calls the model, `citations.py` checks the reply | See a chunk retrieval did not return, or know about users or the ACL |
| `app/policy/` | `tools.py` (registry), `engine.py` (`decide`), `plans.py`, `keys.py` (argument and invocation fingerprints), `executor.py`, `approvals.py`, `recovery.py`, `replies.py`, `sim.py` (the simulated directory) | Import user, group or auth code, or write the access tables (a test reads the source to enforce it) |
| `app/llm/` | `client.py` (the interface and error types), `openai_compat.py`, `fallback.py`, `deadline.py`, `cache.py`, `privacy.py`, `redact.py`, `factory.py`, `fake.py` | Know about users, documents or tools |
| `app/ingest/` | `loader.py` (front matter), `pipeline.py` (one document in one transaction), `cli.py` | Store a document without an ACL |
| `app/db/` | Plain SQL, one module per area: `runs.py`, `run_steps.py`, `documents.py`, `users.py`, `groups.py`, `approvals.py`, `tickets.py`, `audit.py`, `llm_cache.py`, `vector.py`, `session.py`, `seed.py`, `demo_users.py` | Hold business rules; an audit row is written by the caller inside its own transaction |
| `app/observability/` | `context.py` (per-request values), `middleware.py` (request ID), `logging.py` (JSON lines with a fixed field list) | Log a token, a password, a full prompt or document text |
| `app/housekeeping.py`, `app/maintenance.py` | Which background tasks run, and the small thread that runs them | Run a task that is not safe to run twice |
| `app/ui.py`, `app/ui_headers.py` | Serve `static/` under `/ui/` with the Content-Security-Policy and other headers | |
| `app/warmup.py` | Loads both models once (`make demo` runs it so the first question is not slow) | |
| `static/` | `index.html` (chat), `document.html`, `approvals.html`, `runs.html`, with `common.js`, `chat.js`, `document.js`, `approvals.js`, `runs.js`, `style.css` | Use `innerHTML`; text goes in with `textContent` |
| `migrations/versions/` | Alembic migrations `0001` to `0010`; the triggers that guard the audit log and the approval states are in `0008` and `0010` | |
| `eval/` | Question files, metrics and the scripts behind `make eval`, `make leakage`, `make ablation`, `make gate` and the others in the `Makefile` | Call a live model from CI |
| `scripts/smoke.sh` | The checks `make smoke` runs against the running stack | |

The pieces are wired together by passing them in (a database engine, an `LLMClient`, an embedder), not
by importing globals. That is why tests can replace the model with a fake one.

## Data

| Group | Tables |
| --- | --- |
| Who and what they may read | `users`, `groups`, `user_groups`, `documents`, `document_acl`, `chunks` |
| One question, start to finish | `runs`, `run_steps` |
| Actions | `tool_invocations`, `approvals`, `tickets`, `ticket_comments` |
| Record of what happened | `audit_events` (a trigger refuses UPDATE and DELETE) |
| Answer cache | `llm_cache` |
| Evaluation results | `eval_runs` |
| The simulated directory | `sim_accounts`, `sim_services`, `sim_group_memberships` |

Document access and the simulated directory are two separate systems. A tool changes only the
`sim_` tables, so approving `request_group_access` cannot change what anyone can read in Tier0.

## Running it

`docker-compose.yml` starts two services: `db` (the pgvector image) and `app` (non-root, no extra Linux
capabilities, `no-new-privileges`). Models are downloaded once into a named volume. `make demo` builds
a `.env` if there is none, migrates, seeds the demo users, ingests `corpus/`, warms the models and
starts everything. `make smoke` then checks the running stack. CI runs the tests, then the same demo
and smoke commands.

The app starts one background thread (the sweeper). It assumes one app process: the rate limiters and
the sweeper live in that process's memory.

## Where the code differs from the plan in the build brief

| The brief's layout | What is in the repository |
| --- | --- |
| app/db/models.py | No model classes. `app/db/` holds plain SQL functions, one module per area |
| app/api/admin.py | Not built: there is no admin endpoint and no way to change an ACL through the API |
| app/answer/prompt.py | The prompt is built in `app/answer/generate.py` |
| app/orchestrator/states.py | The statuses are plain strings used in `app/db/runs.py` and the flows |
| app/observability/metrics.py and a /metrics endpoint | Not built (the brief marked it optional) |
| An upload endpoint for documents | Not built: documents come in through the ingestion command only |
| static/app.js and three pages | Four pages and several small scripts (`common.js` plus one per page); the extra page is the document viewer that citations link to |
| An eval page in the UI | Not built: results are in `docs/EVAL.md` |
| tests/security, tests/concurrency, tests/fault | Two folders only, `tests/unit/` and `tests/integration/`, with files named by topic |
| eval/ inside the app tree | `eval/` sits at the top level next to `app/` |
| Audit log writable only through a restricted database role | A trigger refuses UPDATE and DELETE. The app owns its tables, so the table owner could switch the trigger off (listed in `docs/THREAT_MODEL.md`) |
| A controllable clock for expiry tests | Tests move the approval's timestamps back an hour instead (the `make_overdue` fixture in `tests/integration/conftest.py`) |

Extra files that the brief's tree did not name: `app/housekeeping.py`, `app/maintenance.py`,
`app/ui.py`, `app/ui_headers.py`, `app/warmup.py`, and in `app/llm/` `deadline.py`, `factory.py` and
`privacy.py`; in `app/policy/` `keys.py`, `plans.py`, `recovery.py` and `replies.py`.

For the controls and what tests them, see `docs/THREAT_MODEL.md`. For why choices were made, see
the notes in `docs/decisions/`.