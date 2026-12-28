"""Citation precision, labelled by hand (decision 0011, "Citation precision").

    python -m eval.citations sheet    # write eval/citation_labels.md from the recorded answers
    python -m eval.citations score    # read your labels and record one eval_runs row per split

The sample is every answered answerable test question, then answered dev questions in order of
SHA-256 of their id, until there are 36. "Answered dev questions" is read literally: it includes
dev questions that should not have been answered. One item is one (answer, cited chunk) pair.
No model is called: the answers are the ones stored by the two e2e runs named in the sheet.
"""

import argparse
import hashlib
import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import Engine, text

from app.db.session import get_engine
from eval.progress import check_test_run
from eval.review_e2e import CHUNK_SQL, load_e2e_run, reply_of
from eval.run_eval import QUESTIONS_FILE, RECORD_SPLIT_SQL, git, recorded_test_run

SHEET = Path("eval/citation_labels.md")
DECISION_NOTE = "docs/decisions/0011-test-split-rule.md"
SAMPLE_SIZE = 36
LABELS = ("supports", "partly", "no")

RUN_SPLIT_SQL = text("SELECT split FROM eval_runs WHERE id = :id")

BLOCK = re.compile(r"^## \d+ \| (dev|test) \| (\S+) \| citation (\d+) \| chunk (\d+)$")
SOURCE_RUNS = re.compile(r"^Source e2e runs: test=(\d+) dev=(\d+)$", re.MULTILINE)

INSTRUCTIONS = """\
For each item, read the answer, then the chunk it cites, and write one word after `label:`.

- `supports`: the chunk backs a claim in the answer.
- `partly`: the chunk is on the same point, but the claim citing it goes further than it says.
- `no`: the chunk does not back any claim in the answer.

Judge only against the text shown. Do not use what you know about the documents, and do not ask a
model. Change nothing except the label lines."""


@dataclass(frozen=True)
class Pair:
    split: str
    question_id: str
    number: int  # the citation's number in the answer
    chunk_id: int
    question: str
    answer: str
    title: str
    heading: str
    chunk: str

    @property
    def key(self) -> tuple[str, str, int, int]:
        return (self.split, self.question_id, self.number, self.chunk_id)


def sample(
    test_ids: Sequence[str], dev_ids: Sequence[str], size: int = SAMPLE_SIZE
) -> list[tuple[str, str]]:
    """(split, question id) of every answer to label."""
    chosen = [("test", i) for i in sorted(test_ids)]
    by_hash = sorted(dev_ids, key=lambda i: hashlib.sha256(i.encode()).hexdigest())
    return chosen + [("dev", i) for i in by_hash[: max(0, size - len(chosen))]]


def _quote(value: str) -> str:
    """Every line is prefixed, so text from a document can never look like a header or label."""
    return "\n".join(f"> {line}" for line in value.strip().splitlines())


def render_sheet(pairs: Sequence[Pair], *, test_run: int, dev_run: int) -> str:
    parts = [
        "# Citation precision labels",
        f"Source e2e runs: test={test_run} dev={dev_run}",
        INSTRUCTIONS,
    ]
    for n, p in enumerate(pairs, start=1):
        parts += [
            f"## {n} | {p.split} | {p.question_id} | citation {p.number} | chunk {p.chunk_id}",
            "**Question**",
            _quote(p.question),
            "**Answer**",
            _quote(p.answer),
            f"**Cited [{p.number}]: {p.title} > {p.heading}**",
            _quote(p.chunk),
            "label:",
        ]
    return "\n\n".join(parts) + "\n"


def parse_sheet(sheet: str) -> tuple[dict[str, int], dict[tuple[str, str, int, int], str]]:
    """The source runs and the label of every item. A missing or unknown label is refused."""
    runs = SOURCE_RUNS.search(sheet)
    if runs is None:
        raise ValueError("the 'Source e2e runs' line is missing from the sheet")
    labels: dict = {}
    keys: list = []
    for line in sheet.splitlines():
        if block := BLOCK.match(line):
            split, question_id, number, chunk_id = block.groups()
            keys.append((split, question_id, int(number), int(chunk_id)))
        elif line.startswith("label:") and keys:
            labels[keys[-1]] = line.removeprefix("label:").strip().lower()
    bad = [f"{k[1]} citation {k[2]}" for k in keys if labels.get(k) not in LABELS]
    if bad:
        raise ValueError(f"label each item {', '.join(LABELS)}. Missing or unknown: {bad}")
    return {"test": int(runs[1]), "dev": int(runs[2])}, labels


def precision(labels: dict[tuple[str, str, int, int], str]) -> dict[str, dict]:
    """Per split. Precision is supports / all labelled pairs: partly does not count."""
    result = {}
    for split in ("test", "dev"):
        values = [v for k, v in labels.items() if k[0] == split]
        if values:
            counts = {label: values.count(label) for label in LABELS}
            result[split] = {
                "answers": len({k[1] for k in labels if k[0] == split}),
                "pairs": len(values),
                **counts,
                "precision": counts["supports"] / len(values),
            }
    return result


def collect(engine: Engine, test_run: int, dev_run: int) -> list[Pair]:
    """The sampled (answer, cited chunk) pairs, checked against what the two runs recorded."""
    with engine.connect() as conn:
        for split, run_id in (("test", test_run), ("dev", dev_run)):
            found = conn.execute(RUN_SPLIT_SQL, {"id": run_id}).scalar_one_or_none()
            if found != split:
                raise SystemExit(f"eval_runs id={run_id} is not a {split}-split run")
    rows = {
        split: {q["question_id"]: q for q in load_e2e_run(engine, run_id)[1]["questions"]}
        for split, run_id in (("test", test_run), ("dev", dev_run))
    }
    test_ids = [i for i, r in rows["test"].items() if r["verdict"] == "answered"]
    dev_ids = [i for i, r in rows["dev"].items() if r["verdict"] in ("answered", "wrong_answer")]
    questions = {
        r["id"]: r["question"]
        for line in QUESTIONS_FILE.read_text(encoding="utf-8").splitlines()
        if line.strip() and (r := json.loads(line))
    }

    pairs = []
    for split, question_id in sample(test_ids, dev_ids):
        _, reply = reply_of(engine, question_id)
        found = []
        for c in reply.get("citations") or []:
            with engine.connect() as conn:
                chunk = conn.execute(CHUNK_SQL, {"id": int(c["chunk_id"])}).one_or_none()
            if chunk is None:
                raise SystemExit(f"{question_id}: a cited chunk is gone. Was the corpus re-read?")
            found.append((c, chunk))
        stored = [[chunk.source_uri, chunk.heading_path] for _, chunk in found]
        if stored != [list(s) for s in rows[split][question_id]["cited"]]:
            raise SystemExit(f"{question_id}: the stored reply is not the one the run recorded")
        pairs += [
            Pair(split, question_id, int(c["number"]), int(c["chunk_id"]), questions[question_id],
                 reply["message"], c["title"], c["heading_path"], chunk.text)
            for c, chunk in found
        ]
    return pairs


def write_sheet(engine: Engine, dev_run: int | None) -> int:
    if SHEET.exists():
        print(f"{SHEET} exists. It may hold your labels, so it is not overwritten.")
        return 1
    test_run = recorded_test_run(engine, "e2e")
    if test_run is None:
        print("no test-split e2e run is recorded")
        return 1
    dev_run = dev_run or load_e2e_run(engine)[0]
    pairs = collect(engine, test_run, dev_run)
    SHEET.write_text(render_sheet(pairs, test_run=test_run, dev_run=dev_run), encoding="utf-8")
    answers = {(p.split, p.question_id) for p in pairs}
    by_split = {s: sum(1 for split, _ in answers if split == s) for s in ("test", "dev")}
    print(f"wrote {SHEET}: {len(answers)} answers {by_split}, {len(pairs)} items to label "
          f"(e2e runs test={test_run} dev={dev_run})")
    return 0


def score(engine: Engine) -> int:
    dirty = bool(git("status", "--porcelain"))
    recorded = recorded_test_run(engine, "citation_precision")
    if problem := check_test_run("test", no_record=False, dirty=dirty, recorded_id=recorded):
        print(problem)
        return 1
    try:
        runs, labels = parse_sheet(SHEET.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(exc)
        return 1
    expected = {p.key for p in collect(engine, runs["test"], runs["dev"])}
    if expected != set(labels):
        print(f"the sheet does not hold the sampled items: missing {sorted(expected - set(labels))}"
              f", extra {sorted(set(labels) - expected)}")
        return 1

    commit = git("rev-parse", "HEAD")
    for split, metrics in precision(labels).items():
        config = {
            "kind": "citation_precision",
            "source_run": runs[split],
            "labels_file": str(SHEET.as_posix()),
            "labeller": "the author, by hand",
            "sample_size": SAMPLE_SIZE,
            "decision_note": DECISION_NOTE,
            "dirty_worktree": False,
        }
        with engine.begin() as conn:
            run_id = conn.execute(
                RECORD_SPLIT_SQL,
                {"commit": commit, "split": split, "n": metrics["answers"],
                 "config": json.dumps(config), "metrics": json.dumps(metrics)},
            ).scalar_one()
        print(f"{split}: citation precision {metrics['supports']}/{metrics['pairs']} = "
              f"{metrics['precision']:.3f} (partly {metrics['partly']}, no {metrics['no']}, "
              f"answers {metrics['answers']})")
        print(f"recorded eval_runs id={run_id} at commit {commit[:10]}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Hand-labelled citation precision.")
    parser.add_argument("command", choices=["sheet", "score"])
    parser.add_argument("--dev-run", type=int, default=None, help="default: newest dev e2e run")
    args = parser.parse_args(argv)
    engine = get_engine()
    return write_sheet(engine, args.dev_run) if args.command == "sheet" else score(engine)


if __name__ == "__main__":
    raise SystemExit(main())
