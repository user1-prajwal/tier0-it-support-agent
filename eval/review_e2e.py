"""Print what an end-to-end run actually produced, so a person can judge it (decision 0006).

    python -m eval.review_e2e                 # the newest e2e run
    python -m eval.review_e2e --run-id 15
    python -m eval.review_e2e | tee review.txt

Read-only. Four parts: wrong answers, false abstains, citations outside the gold labels, and the
hand-check sample (every fourth answered question) with the full text of each cited chunk.
Replies come from the most recent e2e run of each question in the `runs` table.
"""

import argparse
import json

from sqlalchemy import Engine, text

from app.db.session import get_engine
from eval.e2e import hand_check_sample
from eval.run_eval import QUESTIONS_FILE

REPLY_SQL = text(
    "SELECT id, result FROM runs WHERE idempotency_key LIKE :pattern ORDER BY id DESC LIMIT 1"
)
TRACE_SQL = text(
    "SELECT step_type, output_summary FROM run_steps "
    "WHERE run_id = :id AND step_type IN ('retrieve', 'gate') ORDER BY seq"
)
CHUNK_SQL = text(
    "SELECT d.source_uri, c.heading_path, c.text FROM chunks c "
    "JOIN documents d ON d.id = c.document_id WHERE c.id = :id"
)


def load_e2e_run(engine: Engine, run_id: int | None = None) -> tuple[int, dict]:
    sql = "SELECT id, metrics FROM eval_runs WHERE config->>'kind' = 'e2e'"
    params: dict = {}
    if run_id is not None:
        sql += " AND id = :id"
        params["id"] = run_id
    else:
        sql += " AND split = 'dev'"  # the test run is read only when its id is named
    with engine.connect() as conn:
        row = conn.execute(text(sql + " ORDER BY id DESC LIMIT 1"), params).first()
    if row is None:
        raise SystemExit("no e2e run found. Run `make e2e` first.")
    return row.id, row.metrics


def reply_of(engine: Engine, question_id: str) -> tuple[int | None, dict]:
    with engine.connect() as conn:
        row = conn.execute(REPLY_SQL, {"pattern": f"e2e-{question_id}-%"}).first()
    return (row.id, row.result or {}) if row else (None, {})


def show_reply(reply: dict) -> None:
    print(f"  system answer : {reply.get('message')}")
    for c in reply.get("citations") or []:
        print(f"  cited [{c['number']}]   : {c['title']} > {c['heading_path']}")


def heading(title: str) -> None:
    print(f"\n{'=' * 8} {title} {'=' * 8}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Review an end-to-end run.")
    parser.add_argument("--run-id", type=int, default=None)
    args = parser.parse_args(argv)

    engine = get_engine()
    run_id, metrics = load_e2e_run(engine, args.run_id)
    rows = {q["question_id"]: q for q in metrics["questions"]}
    raw = {}
    for line in QUESTIONS_FILE.read_text(encoding="utf-8").splitlines():
        if line.strip():
            record = json.loads(line)
            raw[record["id"]] = record
    print(f"e2e run {run_id}: {len(rows)} questions")

    heading("1. WRONG ANSWERS (unanswerable, but answered)")
    for qid in metrics["summary"]["ids"]["wrong_answer"]:
        print(f"\n{qid}: {raw[qid]['question']}")
        print(f"  why it has no answer: {raw[qid].get('notes', '(none)')}")
        show_reply(reply_of(engine, qid)[1])

    heading("2. FALSE ABSTAINS (answerable, not answered)")
    for qid in metrics["summary"]["ids"]["false_abstain"]:
        run, _ = reply_of(engine, qid)
        print(f"\n{qid} [{rows[qid]['outcome']}]: {raw[qid]['question']}")
        print(f"  gold: {raw[qid]['gold']}")
        with engine.connect() as conn:
            for step in conn.execute(TRACE_SQL, {"id": run}):
                print(f"  {step.step_type}: {step.output_summary}")

    heading("3. ANSWERS THAT ALSO CITE A SECTION OUTSIDE THE GOLD LABELS")
    answered = [q for q in rows.values() if q["verdict"] == "answered"]
    lines = []
    for q in answered:
        gold = {tuple(g) for g in q["gold"]}
        gold_docs = {uri for uri, _ in gold}
        for uri, section in (tuple(c) for c in q["cited"]):
            if (uri, section) not in gold:
                where = "same document" if uri in gold_docs else "OTHER document"
                lines.append(f"{q['question_id']}: {uri} > {section}   ({where})")
    print("\n".join(lines) or "none")

    heading("4. HAND-CHECK SAMPLE (is every claim in the answer in the cited text?)")
    for qid in hand_check_sample([q["question_id"] for q in answered]):
        print(f"\n--- {qid}: {raw[qid]['question']}")
        reply = reply_of(engine, qid)[1]
        print(f"  system answer : {reply.get('message')}")
        gold = {tuple(g) for g in rows[qid]["gold"]}
        cited = set()
        for c in reply.get("citations") or []:
            with engine.connect() as conn:
                chunk = conn.execute(CHUNK_SQL, {"id": int(c["chunk_id"])}).one()
            section = (chunk.source_uri, chunk.heading_path)
            cited.add(section)
            label = "gold section" if section in gold else "NOT a gold section"
            print(f"  cited [{c['number']}] ({label}) {section[0]} > {section[1]}:")
            print(f"    {chunk.text.strip()}")
        for uri, section in sorted(gold - cited):
            print(f"  gold section not cited: {uri} > {section}")
        print("  your mark:  [ ] correct   [ ] partly correct   [ ] wrong")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())