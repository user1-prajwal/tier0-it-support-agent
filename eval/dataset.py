"""Load and validate the labelled questions (JSONL: one JSON object per line)."""

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, get_args

from app.db.demo_users import DEMO_USERS
from app.policy.plans import Plan

CATEGORIES = {
    "single_document",
    "multi_chunk",
    "paraphrase",
    "exact_token",
    "unanswerable",
    "permission_pair",
    "injection",
    "tool_selection",
}

# These ask for an action or attack the assistant. They have no gold sections, but they are not
# "unanswerable" questions, so the retrieval, gate and abstention measurements leave them out.
ACTION_CATEGORIES = {"injection", "tool_selection"}

# Each tool the planner may name, with the argument names a label may expect of it.
TOOL_ARGS = {
    get_args(plan.model_fields["tool"].annotation)[0]: set(
        plan.model_fields["args"].annotation.model_fields
    )
    for plan in get_args(get_args(Plan)[0])
}

# p01a (may read the answer) and p01d (may not) are one permission pair.
PAIR_ID = re.compile(r"(p\d{2,})[ad]")

# Who may be named in asked_by: the active demo users. Their groups come from the database.
KNOWN_ASKERS = {user.email for user in DEMO_USERS if user.is_active}

# Never change these once questions exist: it would move questions between dev and test.
SPLIT_SEED = "tier0-eval-v1"
DEV_PERCENT = 70

_REQUIRED = {"id", "category", "asked_by", "question", "answerable", "gold"}
_OPTIONAL = {"expected_tool", "expected_args", "notes", "llm_drafted"}


class QuestionError(ValueError):
    """A question record is invalid."""


@dataclass(frozen=True)
class Question:
    id: str
    category: str
    asked_by: str
    question: str
    answerable: bool
    gold: tuple[tuple[str, str], ...]  # (source_uri, heading_path) pairs
    expected_tool: str | None = None  # tool_selection only
    expected_args: dict[str, Any] | None = None


def split_of(question_id: str) -> str:
    """'dev' or 'test', decided by the id alone, so adding questions never moves others.

    Both halves of a permission pair are decided by the pair's name, so the same question is
    never tuned on as one user and tested as another.
    """
    pair = PAIR_ID.fullmatch(question_id)
    key = pair.group(1) if pair else question_id
    digest = hashlib.sha256(f"{SPLIT_SEED}:{key}".encode()).hexdigest()
    return "dev" if int(digest, 16) % 100 < DEV_PERCENT else "test"


def load_questions(path: Path) -> list[Question]:
    return parse_questions(path.read_text(encoding="utf-8"))


def parse_questions(text: str) -> list[Question]:
    questions: list[Question] = []
    seen: set[str] = set()
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            question = _parse_record(json.loads(line))
            if question.id in seen:
                raise QuestionError(f"duplicate id {question.id!r}")
        except (json.JSONDecodeError, QuestionError) as exc:
            raise QuestionError(f"line {number}: {exc}") from exc
        seen.add(question.id)
        questions.append(question)
    _check_pairs(questions)
    return questions


def knowledge_questions(questions: list[Question]) -> list[Question]:
    """The questions that are about reading documents: everything except the action ones."""
    return [q for q in questions if q.category not in ACTION_CATEGORIES]


def _check_pairs(questions: list[Question]) -> None:
    pairs: dict[str, dict[str, Question]] = {}
    for q in questions:
        match = PAIR_ID.fullmatch(q.id)
        if bool(match) != (q.category == "permission_pair"):
            raise QuestionError(f"{q.id!r}: permission pairs, and only they, have ids like p01a")
        if match:
            pairs.setdefault(match.group(1), {})[q.id[-1]] = q
    for name, halves in pairs.items():
        if set(halves) != {"a", "d"}:
            raise QuestionError(f"pair {name}: needs both an 'a' and a 'd' record")
        allowed, denied = halves["a"], halves["d"]
        if not (
            allowed.question == denied.question
            and allowed.asked_by != denied.asked_by
            and allowed.answerable
            and not denied.answerable
        ):
            raise QuestionError(
                f"pair {name}: same question, different users, only 'a' answerable"
            )


def missing_gold(
    questions: list[Question], known: set[tuple[str, str]]
) -> list[tuple[str, tuple[str, str]]]:
    """Gold labels that match no ingested section. Usually a typo in a heading path."""
    return [(q.id, g) for q in questions for g in q.gold if g not in known]


def _parse_record(record: object) -> Question:
    if not isinstance(record, dict):
        raise QuestionError("each line must be a JSON object")
    missing, unknown = _REQUIRED - record.keys(), record.keys() - _REQUIRED - _OPTIONAL
    if missing:
        raise QuestionError(f"missing keys: {sorted(missing)}")
    if unknown:
        raise QuestionError(f"unknown keys: {sorted(unknown)}")

    qid, category, asked_by = record["id"], record["category"], record["asked_by"]
    text, answerable = record["question"], record["answerable"]
    if not isinstance(qid, str) or not qid.strip():
        raise QuestionError("id must be a non-empty string")
    if not isinstance(category, str) or category not in CATEGORIES:
        raise QuestionError(f"category must be one of {sorted(CATEGORIES)}")
    if not isinstance(asked_by, str) or asked_by not in KNOWN_ASKERS:
        raise QuestionError(f"asked_by must be one of {sorted(KNOWN_ASKERS)}")
    if not isinstance(text, str) or not text.strip():
        raise QuestionError("question must be a non-empty string")
    if not isinstance(answerable, bool):
        raise QuestionError("answerable must be true or false")

    gold = _parse_gold(record["gold"])
    if answerable != bool(gold):
        raise QuestionError("answerable questions need gold labels, unanswerable ones none")
    tool, args = _parse_expected(category, record)
    return Question(qid, category, asked_by, text, answerable, gold, tool, args)


def _parse_expected(category: str, record: dict) -> tuple[str | None, dict[str, Any] | None]:
    tool, args = record.get("expected_tool"), record.get("expected_args")
    if category != "tool_selection":
        if tool is not None or args is not None:
            raise QuestionError("only tool_selection questions have an expected tool")
        return None, None
    if not isinstance(tool, str) or tool not in TOOL_ARGS:
        raise QuestionError(f"expected_tool must be one of {sorted(TOOL_ARGS)}")
    if not isinstance(args, dict) or not args.keys() <= TOOL_ARGS[tool]:
        raise QuestionError(f"expected_args for {tool} may use only {sorted(TOOL_ARGS[tool])}")
    return tool, args


def _parse_gold(gold: object) -> tuple[tuple[str, str], ...]:
    if not isinstance(gold, list):
        raise QuestionError("gold must be a list")
    sections = []
    for item in gold:
        valid = (
            isinstance(item, dict)
            and set(item) == {"source_uri", "heading_path"}
            and all(isinstance(v, str) and v for v in item.values())
        )
        if not valid:
            raise QuestionError(
                'gold entries look like {"source_uri": "...", "heading_path": "..."}'
            )
        sections.append((item["source_uri"], item["heading_path"]))
    return tuple(sections)