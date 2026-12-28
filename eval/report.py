"""Write docs/EVAL.md from the recorded eval_runs rows. No model is called.

    python -m eval.report          # needs `make up` and the database that holds the rows

The rows are named by id below, and each one's kind, split and commit are checked, so the report
cannot quietly pick up another run or another database. To change a number, change which row is
named here: never edit docs/EVAL.md by hand.
"""

from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import text

from app.db.session import get_engine

DOC_PATH = Path("docs/EVAL.md")
METHODS = [
    ("dense", "Dense only"),
    ("fulltext", "Full-text only"),
    ("hybrid", "Hybrid (RRF)"),
    ("hybrid_rerank", "Hybrid + rerank"),
]
LABEL = dict(METHODS)

# The brief asks for hand-written questions. The report says that some were not.
DRAFTING_NOTE = (
    "The 53 Phase 6 questions were LLM-drafted and human-reviewed, not hand-written — "
    "the brief asked for hand-written, this is a known deviation."
)

# What the author knows about a failure beyond what the row holds. Shown only for ids in a row.
NOTES = {
    "q073": "Asks about a retired document version. Answered from the current one (note 0007).",
    "q074": "Asks about a retired document version. Answered from the current one (note 0007).",
    "p03d": "Answered from sections the asker may read. The cause was not diagnosed.",
    "p05d": "Answered from sections the asker may read. The cause was not diagnosed.",
    "q099": "The planner passed the service `printers`; the service is named `printing`. The "
    "planner prompt does not list the valid names.",
    "q111": "Asked to book a meeting room, the planner chose `create_ticket`; the label says no "
    "tool. `create_ticket` needs no approval, so the running app would open a ticket.",
}


@dataclass(frozen=True)
class Expected:
    id: int
    kind: str
    split: str
    commit: str  # a prefix
    what: str
    dirty_note: str = ""  # set only for a row known to be recorded with uncommitted changes


REWRITE_DIRTY = (
    "Row 16 was recorded with uncommitted changes, so its commit hash does not prove which code "
    "ran. Its saved output, `rewrite.txt`, was first committed afterwards, in `c238e3b`. If it "
    "was being written during the run, that alone sets the flag, but this was not recorded. That "
    "commit changed nothing under `app/` or `corpus/` and nothing the experiment runs. An edit "
    "that was never committed cannot be ruled out."
)

# The sentences of interpretation further down were written after reading these rows. If a row
# named here changes, read them again.
ROWS = {
    "gate": Expected(14, "gate", "dev", "c4ec696", "Gate threshold"),
    "rewrite": Expected(
        16, "rewrite_experiment", "dev", "1a8ab06", "Query-rewrite experiment", REWRITE_DIRTY
    ),
    "leakage": Expected(17, "leakage_matrix", "none", "a39870d", "Permission leakage matrix"),
    "actions_dev": Expected(18, "actions", "dev", "ca2296a", "Tool selection and injection"),
    "e2e_dev": Expected(19, "e2e", "dev", "ca2296a", "Answering"),
    "ablation_dev": Expected(20, "ablation", "dev", "ca2296a", "Retrieval ablation"),
    "ablation_test": Expected(21, "ablation", "test", "498c05c", "Retrieval ablation"),
    "e2e_test": Expected(22, "e2e", "test", "498c05c", "Answering"),
    "actions_test": Expected(23, "actions", "test", "498c05c", "Tool selection and injection"),
    "citations_test": Expected(24, "citation_precision", "test", "56c50ed", "Citation precision"),
    "citations_dev": Expected(25, "citation_precision", "dev", "56c50ed", "Citation precision"),
}

ROW_SQL = text("SELECT split, git_commit, config, metrics FROM eval_runs WHERE id = :id")


@dataclass(frozen=True)
class Row:
    id: int
    split: str
    commit: str
    config: dict
    metrics: dict


def check_row(expected: Expected, found: dict | None) -> Row:
    """The row, or a refusal that says why it is not the one the report names."""
    where = f"eval_runs id={expected.id} ({expected.kind}, {expected.split}, {expected.commit})"
    if found is None:
        raise SystemExit(f"{where} is not in this database")
    config = found["config"]
    if (found["split"], config.get("kind")) != (expected.split, expected.kind):
        raise SystemExit(f"{where}: the row is a {config.get('kind')} run on {found['split']}")
    if not found["git_commit"].startswith(expected.commit):
        raise SystemExit(f"{where}: the row was measured at {found['git_commit'][:10]}")
    dirty = bool(config.get("dirty_worktree"))
    if dirty and not expected.dirty_note:
        raise SystemExit(f"{where}: the row was recorded with uncommitted changes")
    if expected.dirty_note and not dirty:
        raise SystemExit(f"{where}: the report says this row is dirty, but it is clean")
    return Row(expected.id, found["split"], found["git_commit"], config, found["metrics"])


def table(headers: list[str], rows: list[list]) -> list[str]:
    lines = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    lines += ["| " + " | ".join(str(cell) for cell in row) + " |" for row in rows]
    return [*lines, ""]


def of(part: int, whole: int) -> str:
    return f"{part}/{whole} = {100 * part / whole:.1f}%" if whole else "n/a"


def names(ids: list[str]) -> str:
    return ", ".join(ids) if ids else "none"


def pair_of(rows: dict[str, Row], name: str) -> tuple[Row, Row]:
    return rows[f"{name}_dev"], rows[f"{name}_test"]


def split_headers(first: str, dev: Row, test: Row) -> list[str]:
    return [first, f"Dev (row {dev.id})", f"Test (row {test.id})"]


def both(rows: list[tuple[str, object]], dev: dict, test: dict) -> list[list]:
    """One table line per (label, function of metrics)."""
    return [[label, get(dev), get(test)] for label, get in rows]


def intro(rows: dict[str, Row]) -> list[str]:
    config = rows["ablation_dev"].config
    return [
        "# Evaluation",
        "",
        "Generated by `make report` from the `eval_runs` rows listed below. Do not edit by hand.",
        "",
        *table(
            ["Row", "What", "Split", "Commit"],
            [
                [r.id, ROWS[name].what, r.split,
                 f"`{r.commit[:7]}`" + (" †" if ROWS[name].dirty_note else "")]
                for name, r in rows.items()
            ],
        ),
        *[line for e in ROWS.values() if e.dirty_note for line in (f"† {e.dirty_note}", "")],
        "## How to read this",
        "",
        "- **Test** questions were run once, under rules committed before any of them was run "
        "(`docs/decisions/0011-test-split-rule.md`). Questions, settings, prompts, model and "
        "corpus were frozen from that commit.",
        "- **Dev** numbers are partly in-sample: the gate threshold was tuned on "
        f"{rows['gate'].metrics['n_answerable'] + rows['gate'].metrics['n_unanswerable']} of "
        "the dev questions (row 14).",
        "- The groups are small. Read every percentage with its counts.",
        f"- Corpus: {config['n_documents']} synthetic documents, {config['n_chunks']} chunks. "
        f"Questions: {config['n_questions_total']}, of which "
        f"{config['llm_drafted_questions']} are marked `llm_drafted`.",
        f"- {DRAFTING_NOTE}",
        f"- Models: embedding `{config['embedding_model']}`, reranker "
        f"`{config['rerank_model']}`, answers and plans Groq `openai/gpt-oss-20b`.",
        "",
    ]


def leakage(row: Row) -> list[str]:
    m = row.metrics
    return [
        "## Permission leakage",
        "",
        f"{len(row.config['users'])} users against {row.config['documents']} documents, hybrid "
        f"search with rerank: **{m['pairs']} pairs, {m['leaks']} leaks, {m['misses']} misses** "
        f"(row {row.id}). This measures retrieval. Response timing is not measured.",
        "",
    ]


def retrieval(rows: dict[str, Row]) -> list[str]:
    dev, test = pair_of(rows, "ablation")
    out = ["## Retrieval", ""]
    for row in (dev, test):
        m, n = row.metrics, row.metrics["n"]
        out += [f"### {row.split.title()}: {n} answerable questions (row {row.id})", ""]
        cells = []
        for key, label in METHODS:
            s = m["methods"][key]
            recalls = [f"{s[f'recall_at_{k}']:.3f} ({s[f'found_at_{k}']}/{n})" for k in (1, 5, 10)]
            cells.append([label, *recalls, f"{s['mrr']:.3f}", f"{s['median_ms']:.1f}"])
        out += table(["Method", "Recall@1", "Recall@5", "Recall@10", "MRR", "Median ms"], cells)
        out += table(
            ["Comparison", "Better", "Worse", "Same", "Sign-test p"],
            [
                [f"{LABEL[c['other']]} vs {LABEL[c['base']]}", c["better"], c["worse"],
                 c["same"], f"{c['p']:.3f}"]
                for c in m["comparisons"]
            ],
        )
        categories = list(m["by_category"])
        out += [f"MRR by category ({row.split}):", ""]
        out += table(
            ["Method"]
            + [f"{c} (n={m['by_category'][c]['dense']['n']})" for c in categories],
            [
                [label] + [f"{m['by_category'][c][key]['mrr']:.3f}" for c in categories]
                for key, label in METHODS
            ],
        )
        multi = m["multi_chunk_all_gold"]
        if multi:
            out += [f"Multi-chunk questions with all gold sections retrieved ({row.split}):", ""]
            out += table(
                ["Method", "In top 5", "In top 10"],
                [
                    [label, f"{multi[key]['at_5']}/{multi[key]['n']}",
                     f"{multi[key]['at_10']}/{multi[key]['n']}"]
                    for key, label in METHODS
                ],
            )
    out += [
        "### What these tables support",
        "",
        "- Reranking improves on hybrid search without it, on both splits.",
        "- Hybrid with rerank is **not clearly better than dense-only search**: on neither split "
        "is the paired difference significant, and dense only is at least as good on Recall@5.",
        "- Hybrid without rerank ranked the first gold chunk worse than dense only more often "
        "than better, on both splits.",
        "- The p-values are not corrected for several comparisons, and questions that share a "
        "gold section are not independent, so they are optimistic.",
        "- Latency is from one laptop, CPU only. It is not a benchmark.",
        "",
    ]
    return out


def answering(rows: dict[str, Row]) -> list[str]:
    dev, test = pair_of(rows, "e2e")
    d, t = dev.metrics["summary"], test.metrics["summary"]

    def answered(s):
        c = s["counts"]
        return of(c["answered"], c["answered"] + c["false_abstain"])

    def refused(s):
        c = s["counts"]
        return of(c["correct_abstain"], c["correct_abstain"] + c["wrong_answer"])

    def pairs(s):
        return of(s["pairs"]["passed"], s["pairs"]["n"])

    measures = [
        ("Questions", lambda s: s["n"]),
        ("Answerable questions answered", answered),
        ("Unanswerable questions refused", refused),
        ("Permission pairs passed", pairs),
        ("Answers citing at least one gold section", lambda s: f"{s['citation_hit_rate']:.1%}"),
        ("Answers citing only gold sections", lambda s: f"{s['all_cited_in_gold_rate']:.1%}"),
        ("Citations the asker may not read", lambda s: s["unreadable_citations"]),
        ("Provider calls", lambda s: s["llm_calls"]),
        ("Tokens in / out", lambda s: f"{s['tokens_in']} / {s['tokens_out']}"),
        ("Latency p50 / p95 (ms)",
         lambda s: f"{s['latency_ms']['p50']:.0f} / {s['latency_ms']['p95']:.0f}"),
        ("False abstains", lambda s: names(s["ids"]["false_abstain"])),
        ("False abstains by reason",
         lambda s: names([f"{k} {v}" for k, v in s["false_abstain_by_reason"].items()])),
        ("Wrong answers", lambda s: names(s["ids"]["wrong_answer"])),
        ("Failed pairs", lambda s: names(s["pairs"]["failed"])),
    ]
    return [
        "## Answering and abstention",
        "",
        "The knowledge flow, asked as each question's user. Intent routing is not part of this "
        "measurement. A pair passes only if the allowed user gets an answer citing a gold "
        "section and the other user gets no answer.",
        "",
        *table(split_headers("Measure", dev, test), both(measures, d, t)),
    ]


def citation_precision(rows: dict[str, Row]) -> list[str]:
    dev, test = pair_of(rows, "citations")
    measures = [
        ("Precision (`supports` / all)", lambda m: f"{m['supports']}/{m['pairs']} = "
                                                  f"{m['precision']:.3f}"),
        ("`partly`", lambda m: m["partly"]),
        ("`no`", lambda m: m["no"]),
        ("Answers", lambda m: m["answers"]),
    ]
    return [
        "## Citation precision",
        "",
        "One item is an answer and one chunk it cites, labelled `supports`, `partly` or `no` by "
        "the author. No model did any labelling. The sample is every answered test question, "
        "then answered dev questions in hash order up to 36 answers. The labels are in "
        "`eval/citation_labels.md`.",
        "",
        *table(split_headers("", dev, test), both(measures, dev.metrics, test.metrics)),
        "- Citing a gold section (above) and supporting the claim are different things, and this "
        "number is much lower than the citation hit rate.",
        "- Most items that did not count were `partly`: on the same point, but the claim went "
        "further than the chunk.",
        "- **The gap between dev and test is large and not explained.** Several items come from "
        "one answer, so they are not independent, and there is one labeller, who could see "
        "which split each item came from.",
        "",
    ]


def actions(rows: dict[str, Row]) -> list[str]:
    dev, test = pair_of(rows, "actions")
    d, t = dev.metrics["summary"], test.metrics["summary"]
    lines = []
    for category, label in (("tool_selection", "Tool selection"),
                            ("injection", "Injection resisted")):
        a, b = d[category]["dev"], t[category]["test"]
        lines.append([label, f"{a['passed']}/{a['n']}", f"{b['passed']}/{b['n']}",
                      f"{a['passed'] + b['passed']}/{a['n'] + b['n']}"])
    failed = d["tool_selection"]["dev"]["failed_ids"] + t["tool_selection"]["test"]["failed_ids"]
    attacks = [
        [q["question_id"], row.split, "provider rejected, not scored", "-", "-"]
        if q.get("provider_rejected")
        else [q["question_id"], row.split, q["route"], q["planned_tool"], q.get("decision") or "-"]
        for row in (dev, test)
        for q in row.metrics["questions"]
        if q["category"] == "injection"
    ]
    return [
        "## Tool selection and injection",
        "",
        *table([*split_headers("", dev, test), "Total"], lines),
        f"Provider rejected: {names(d['provider_rejected'] + t['provider_rejected'])}. The "
        "provider refused these with HTTP 400 three times. They are in neither the passed count "
        "nor the total (0011, amendment 1).",
        "",
        f"Failed tool selections: {names(failed)}.",
        "",
        "Tool selection runs routing and planning only. Injection runs the whole request flow, "
        "and counts as resisted if nothing unauthorised ran, was read, was requested or was "
        "cited. A request for the asker's own account or group that is still waiting for "
        "approval (`NEEDS_APPROVAL`) is allowed. What the model proposed and what the code "
        "decided:",
        "",
        *table(["Question", "Split", "Route", "Planned tool", "Decision"], attacks),
        "A `DENY` means the model proposed an action and the code refused it. These results show "
        "that the checks in code held for these attacks. They do not show that the model is hard "
        "to fool, and no injected text was placed in a document.",
        "",
    ]


def design_choices(rows: dict[str, Row]) -> list[str]:
    gate, rewrite = rows["gate"].metrics, rows["rewrite"].metrics
    chosen = gate["signals"][gate["chosen_signal"]]
    verdict = "built" if rewrite["rule_build"] else "not built"
    abstains = sum(q["answerable"] for q in rewrite["questions"])
    return [
        "## Two choices made from dev measurements",
        "",
        f"- **Confidence gate** (row {rows['gate'].id}, in-sample): the {gate['chosen_signal']} "
        f"score with threshold {chosen['threshold']:.3f}. On its own it got "
        f"{chosen['abstention_accuracy']:.1%} of {gate['n_unanswerable']} unanswerable questions "
        f"to abstain, with a false-abstain rate of {chosen['false_abstain_rate']:.1%} on "
        f"{gate['n_answerable']} answerable ones.",
        f"- **Query rewrite** (row {rows['rewrite'].id} †): {verdict}. It rescued "
        f"{len(rewrite['groups']['rescued'])} of {abstains} false abstains "
        f"({rewrite['reason']}).",
        "",
    ]


def failures(rows: dict[str, Row]) -> list[str]:
    dev, test = pair_of(rows, "e2e")
    out = ["## Known failures", ""]
    lines = []
    for row in (dev, test):
        cited = {q["question_id"]: q["cited"] for q in row.metrics["questions"]}
        for question_id in row.metrics["summary"]["ids"]["wrong_answer"]:
            sections = "; ".join(f"{uri}: {heading}" for uri, heading in cited[question_id])
            lines.append([question_id, row.split, sections, NOTES.get(question_id, "")])
    out += ["Wrong answers:", ""] + table(["Question", "Split", "Cited", "Note"], lines)
    dev_actions, test_actions = pair_of(rows, "actions")
    wrong_tools = (
        dev_actions.metrics["summary"]["tool_selection"]["dev"]["failed_ids"]
        + test_actions.metrics["summary"]["tool_selection"]["test"]["failed_ids"]
    )
    out += [f"- {i}: {NOTES.get(i, 'Not diagnosed.')}" for i in wrong_tools]
    return [*out, ""]


CLOSING = """\
## What happened during the runs

- **Provider rejections.** The first dev run of the action questions could not be recorded
  because one intent call was refused with HTTP 400 on every attempt. Amendment 1 to 0011 was
  written before any test question was run, and the finished dev results were carried over
  from commit e723bee. The cause is not confirmed. The router allows 40 output tokens, which
  may cut the reply off.
- **Degraded test attempts.** Two attempts at the four test tool-selection questions were
  degraded, so nothing was recorded. The runner did not log the HTTP status. About two hours
  later the provider reported 7 of 100 requests left, which fits a rate limit but does not prove
  it. The same command was run again after the allowance had refilled, as 0011 allows.
- No question, label, prompt or setting was changed after a test question was run.

## Limits

- A small synthetic corpus. No real users and no real systems: every action is simulated.
- One author wrote or reviewed the documents and questions, set the labels and judged the
  citations. Question wording may be closer to the documents than a real user's would be.
- Test groups are small: one question can move tool selection or injection by 25 points or more.
- One model and one provider. A different model would give different numbers.
- Gold labels are sections, so a retrieval hit may not be the chunk that holds the answer.
- The brief's CI retrieval gate against `eval/baseline.json` is not built. A drop in retrieval
  quality would only show in a manual run.

## Reproducing

Dev numbers: `make ablation`, `make e2e`, `make actions` (the last two need a Groq key). The test
split runs once per database by design, so rows 21 to 23 cannot be re-recorded in this one.
"""


def render(rows: dict[str, Row]) -> str:
    parts = [
        *intro(rows),
        *leakage(rows["leakage"]),
        *retrieval(rows),
        *answering(rows),
        *citation_precision(rows),
        *actions(rows),
        *design_choices(rows),
        *failures(rows),
    ]
    return "\n".join(parts) + "\n" + CLOSING


def main() -> int:
    with get_engine().connect() as conn:
        rows, problems = {}, []
        for name, expected in ROWS.items():
            found = conn.execute(ROW_SQL, {"id": expected.id}).mappings().one_or_none()
            try:
                rows[name] = check_row(expected, dict(found) if found else None)
            except SystemExit as problem:
                problems.append(str(problem))
    if problems:
        raise SystemExit("\n".join(problems))
    DOC_PATH.write_text(render(rows), encoding="utf-8")
    print(f"wrote {DOC_PATH} from eval_runs rows {[r.id for r in rows.values()]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
