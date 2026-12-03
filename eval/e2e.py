"""Scoring for the end-to-end evaluation (docs/decisions/0006). Pure functions.

No database and no model here, so every rule below is unit-tested. The runner (run_e2e.py)
only collects one Outcome per question and hands the list to summarize().
"""

import math
from collections import Counter
from dataclasses import dataclass

# The internal reasons a run ends without an answer (runs.outcome). Anything else that is not
# "answered" or "provider_unavailable" is an "error": never silently counted as an abstention.
ABSTAIN_OUTCOMES = {"no_relevant_context", "model_declined", "invalid_output"}
VERDICTS = ("answered", "false_abstain", "correct_abstain", "wrong_answer", "degraded", "error")

Section = tuple[str, str]  # (source_uri, heading_path), the same shape as the gold labels


@dataclass(frozen=True)
class Outcome:
    """What one question produced."""

    question_id: str
    category: str
    answerable: bool
    outcome: str  # runs.outcome
    cited: tuple[Section, ...]  # every section the answer cited
    gold: tuple[Section, ...]
    tokens_in: int
    tokens_out: int
    llm_calls: int  # real provider calls: a cache hit is not one
    latency_ms: float  # the whole run, wall clock
    unreadable_citations: int = 0  # citations to a section the asker may not read
    cached_calls: int = 0  # answer calls served from the eval cache instead of the provider


def verdict(o: Outcome) -> str:
    if o.outcome == "provider_unavailable":
        return "degraded"  # the provider failed: infrastructure, not a quality result
    if o.outcome == "answered":
        return "answered" if o.answerable else "wrong_answer"
    if o.outcome in ABSTAIN_OUTCOMES:
        return "false_abstain" if o.answerable else "correct_abstain"
    return "error"


def hand_check_sample(answered_ids: list[str], every: int = 4) -> list[str]:
    """The questions the author reads by hand (decision 0006): every fourth answered one by id."""
    return sorted(answered_ids)[::every]


def _rate(part: int, whole: int) -> float | None:
    return part / whole if whole else None  # no question of that kind ran: no rate, not 0 or 100


def _percentile(values: list[float], percent: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(percent / 100 * len(ordered)) - 1)]  # nearest rank


def summarize(outcomes: list[Outcome]) -> dict:
    verdicts = [(o, verdict(o)) for o in outcomes]
    counts = Counter(v for _, v in verdicts)

    def reasons(kind: str) -> dict[str, int]:
        return dict(Counter(o.outcome for o, v in verdicts if v == kind))

    answered = [o for o, v in verdicts if v == "answered"]
    hits = [o for o in answered if any(section in o.gold for section in o.cited)]
    clean = [o for o in answered if o.cited and all(section in o.gold for section in o.cited)]

    ran = counts["answered"] + counts["false_abstain"] + counts["wrong_answer"]
    ran += counts["correct_abstain"]  # every question that reached a real decision
    latencies = [o.latency_ms for o in outcomes]

    by_category: dict[str, dict[str, int]] = {}
    for o, v in verdicts:
        row = by_category.setdefault(o.category, {"n": 0})
        row["n"] += 1
        row[v] = row.get(v, 0) + 1

    return {
        "n": len(outcomes),
        "n_answerable": sum(o.answerable for o in outcomes),
        "n_unanswerable": sum(not o.answerable for o in outcomes),
        "counts": {v: counts[v] for v in VERDICTS},
        "ids": {v: [o.question_id for o, kind in verdicts if kind == v] for v in VERDICTS},
        "false_abstain_by_reason": reasons("false_abstain"),
        "correct_abstain_by_reason": reasons("correct_abstain"),
        "false_abstain_rate": _rate(
            counts["false_abstain"], counts["answered"] + counts["false_abstain"]
        ),
        "wrong_answer_rate": _rate(
            counts["wrong_answer"], counts["wrong_answer"] + counts["correct_abstain"]
        ),
        "decision_accuracy": _rate(counts["answered"] + counts["correct_abstain"], ran),
        "citation_hit_rate": _rate(len(hits), len(answered)),
        "all_cited_in_gold_rate": _rate(len(clean), len(answered)),
        "unreadable_citations": sum(o.unreadable_citations for o in outcomes),
        "llm_calls": sum(o.llm_calls for o in outcomes),
        "cached_calls": sum(o.cached_calls for o in outcomes),
        "tokens_in": sum(o.tokens_in for o in outcomes),
        "tokens_out": sum(o.tokens_out for o in outcomes),
        "latency_ms": {"p50": _percentile(latencies, 50), "p95": _percentile(latencies, 95)},
        "by_category": by_category,
    }