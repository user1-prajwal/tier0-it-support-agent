"""Step 9b: prove the real chain works, with your own key, one small step at a time.

    make live-check
    make live-check ARGS='--question "How do I connect to the VPN?" --email bob@demo.local'

1. Show the provider chain the settings produce (names and trust classes, never keys).
2. One tiny JSON-mode call: latency, tokens, and whether the reply parses.
3. One real question through the real pipeline (real models, the permission filter, the gate,
   the provider, the citation check), then the trace the run left behind.

The answer cache is forced off here, so every run really contacts the provider.
Needs: `make up`, `make migrate`, `make seed`, `make ingest`, and a provider key in .env.
"""

import argparse
import json
import time
import uuid

from sqlalchemy import text

from app.config import Settings
from app.db.runs import create_or_get_run, hash_request
from app.db.session import get_engine
from app.db.users import get_user_by_email
from app.llm.factory import LLMConfigError, build_llm
from app.llm.fallback import AllProvidersFailed
from app.llm.privacy import question_message
from app.orchestrator.runner import answer_question
from app.orchestrator.wiring import build_pipeline, load_embedder, load_reranker

DEFAULT_QUESTION = "What is the approved sequence for resetting a work-account password?"
PING = 'Reply with exactly this JSON and nothing else: {"ok": true}'

TRACE_SQL = text(
    """
    SELECT seq, step_type, provider, model, trust_class, tokens_in, tokens_out,
           round(latency_ms::numeric, 0), cached, error
    FROM run_steps WHERE run_id = :id ORDER BY seq
    """
)


def show_chain(settings: Settings):
    try:
        stack = build_llm(settings)
    except LLMConfigError as exc:
        print(f"NOT CONFIGURED: {exc}")
        return None
    print("1. provider chain (in order):")
    for name, trust in stack.trust_classes.items():
        print(f"   - {name}  trust_class={trust}")
    for name, why in stack.dropped:
        print(f"   - left out: {name} ({why})")
    print(f"   model_id={stack.model_id}  run_deadline={stack.run_deadline_s:g}s")
    return stack


def ping(stack) -> bool:
    print("2. one JSON-mode call:")
    started = time.perf_counter()
    try:
        result = stack.llm.chat([question_message(PING)], json_mode=True)
    except AllProvidersFailed as exc:
        print(f"   FAILED: {exc}")
        return False
    try:
        parsed = json.loads(result.text)
        parse = f"parsed ok -> {parsed}"
    except json.JSONDecodeError:
        parse = f"NOT valid JSON, got {result.text!r:.80}"
    wall = (time.perf_counter() - started) * 1000
    print(f"   provider={result.provider} model={result.model}")
    print(f"   tokens in={result.tokens_in} out={result.tokens_out}  "
          f"latency={result.latency_ms:.0f}ms (wall {wall:.0f}ms)")
    print(f"   reply: {parse}")
    return True


def end_to_end(settings: Settings, stack, email: str, question: str) -> bool:
    print("3. one real question through the whole pipeline:")
    engine = get_engine()
    user = get_user_by_email(engine, email)
    if user is None:
        print(f"   no user {email}. Run `make seed` first.")
        return False

    started = time.perf_counter()
    embedder, reranker = load_embedder(settings), load_reranker(settings)
    print(f"   models loaded in {time.perf_counter() - started:.1f}s")

    live = settings.model_copy(update={"llm_cache": "off"})
    pipe = build_pipeline(live, engine, embedder, reranker, stack)
    run, _ = create_or_get_run(
        engine,
        user_id=user.id,
        idempotency_key=f"live-check-{uuid.uuid4()}",
        question=question,
        request_hash=hash_request({"question": question}),
    )
    started = time.perf_counter()
    public = answer_question(pipe, user, run)
    print(f"   asked as {email}: {question}")
    print(f"   run {run.id} finished in {time.perf_counter() - started:.1f}s")
    print(f"   status : {public['status']}")
    print(f"   message: {public['message']}")
    for c in public.get("citations") or []:
        print(f"   source : {c.get('title')}  >  {c.get('heading_path')}")

    print("   trace (seq, step, provider, model, trust, tokens in/out, ms, cached, error):")
    with engine.connect() as conn:
        for row in conn.execute(TRACE_SQL, {"id": run.id}):
            print("   ", tuple(row))
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check the real provider chain end to end.")
    parser.add_argument("--email", default="alice@demo.local")
    parser.add_argument("--question", default=DEFAULT_QUESTION)
    args = parser.parse_args(argv)

    settings = Settings()
    stack = show_chain(settings)
    if stack is None or not ping(stack):
        return 1
    return 0 if end_to_end(settings, stack, args.email, args.question) else 1


if __name__ == "__main__":
    raise SystemExit(main())