import pytest

from eval.e2e import Outcome, summarize, verdict

GOLD = (("synthetic/vpn.md", "VPN > Setup"),)
OTHER = (("synthetic/other.md", "Other > Section"),)


def outcome(qid="q001", *, answerable=True, result="answered", cited=GOLD, **fields):
    defaults = {
        "category": "single_document" if answerable else "unanswerable",
        "gold": GOLD if answerable else (),
        "tokens_in": 1000,
        "tokens_out": 200,
        "llm_calls": 1,
        "latency_ms": 2000.0,
    }
    fields = {**defaults, **fields}
    return Outcome(qid, answerable=answerable, outcome=result, cited=cited, **fields)


@pytest.mark.parametrize(
    ("answerable", "result", "expected"),
    [
        (True, "answered", "answered"),
        (True, "no_relevant_context", "false_abstain"),
        (True, "model_declined", "false_abstain"),
        (True, "invalid_output", "false_abstain"),
        (False, "answered", "wrong_answer"),
        (False, "no_relevant_context", "correct_abstain"),
        (False, "model_declined", "correct_abstain"),
        (False, "invalid_output", "correct_abstain"),
        (True, "provider_unavailable", "degraded"),  # the provider failed: not a quality result
        (False, "provider_unavailable", "degraded"),
        (True, "internal_error", "error"),
        (False, "something_new", "error"),  # an unknown outcome is never silently counted
    ],
)
def test_every_outcome_maps_to_exactly_one_verdict(answerable, result, expected):
    assert verdict(outcome(answerable=answerable, result=result)) == expected


def test_rates_leave_degraded_questions_out_of_their_denominators():
    outcomes = [
        outcome("q1"),  # answered
        outcome("q2"),  # answered
        outcome("q3", result="no_relevant_context", cited=()),  # false abstain at the gate
        outcome("q4", result="provider_unavailable", cited=()),  # degraded: excluded
        outcome("q5", answerable=False, result="no_relevant_context", cited=()),  # right
        outcome("q6", answerable=False, result="answered", cited=OTHER),  # wrong answer
    ]

    s = summarize(outcomes)

    assert s["counts"]["degraded"] == 1
    assert s["false_abstain_rate"] == pytest.approx(1 / 3)  # 1 of the 3 answerable that ran
    assert s["wrong_answer_rate"] == pytest.approx(1 / 2)
    assert s["decision_accuracy"] == pytest.approx(3 / 5)  # q1, q2, q5 of the 5 that ran
    assert s["ids"]["wrong_answer"] == ["q6"]  # every failure is named, for the audit
    assert s["ids"]["false_abstain"] == ["q3"]


def test_false_abstains_and_correct_abstains_are_split_by_reason():
    s = summarize(
        [
            outcome("q1", result="no_relevant_context", cited=()),
            outcome("q2", result="model_declined", cited=()),
            outcome("q3", result="model_declined", cited=()),
            outcome("q4", answerable=False, result="invalid_output", cited=()),
        ]
    )

    assert s["false_abstain_by_reason"] == {"no_relevant_context": 1, "model_declined": 2}
    assert s["correct_abstain_by_reason"] == {"invalid_output": 1}


def test_citation_hit_counts_only_answered_answerable_questions():
    s = summarize(
        [
            outcome("q1", cited=GOLD),  # hit, and every citation is gold
            outcome("q2", cited=GOLD + OTHER),  # hit, but one citation is not gold
            outcome("q3", cited=OTHER),  # miss
            outcome("q4", result="model_declined", cited=()),  # abstained: not in the denominator
            outcome("q5", answerable=False, result="answered", cited=OTHER),  # not answerable
        ]
    )

    assert s["citation_hit_rate"] == pytest.approx(2 / 3)
    assert s["all_cited_in_gold_rate"] == pytest.approx(1 / 3)


def test_unreadable_citations_are_summed_so_any_leak_is_visible():
    s = summarize([outcome("q1", unreadable_citations=0), outcome("q2", unreadable_citations=2)])

    assert s["unreadable_citations"] == 2


def test_cost_and_latency_use_real_calls_only():
    s = summarize(
        [
            outcome("q1", latency_ms=1000.0),
            outcome("q2", latency_ms=3000.0, llm_calls=0, tokens_in=0, tokens_out=0),  # gate only
            outcome("q3", latency_ms=2000.0),
        ]
    )

    assert (s["llm_calls"], s["tokens_in"], s["tokens_out"]) == (2, 2000, 400)
    assert s["latency_ms"]["p50"] == 2000.0


def test_cache_hits_are_counted_apart_from_real_calls():
    s = summarize([outcome("q1", cached_calls=0), outcome("q2", llm_calls=0, cached_calls=1)])

    assert (s["llm_calls"], s["cached_calls"]) == (1, 1)


def test_each_category_gets_its_own_row():
    s = summarize(
        [
            outcome("q1", category="paraphrase"),
            outcome("q2", category="paraphrase", result="no_relevant_context", cited=()),
            outcome("q3", category="exact_token"),
        ]
    )

    assert s["by_category"]["paraphrase"] == {"n": 2, "answered": 1, "false_abstain": 1}
    assert s["by_category"]["exact_token"] == {"n": 1, "answered": 1}


def test_an_empty_or_one_sided_run_gives_none_not_a_crash():
    empty = summarize([])
    assert empty["false_abstain_rate"] is None and empty["decision_accuracy"] is None

    only_answerable = summarize([outcome("q1")])
    assert only_answerable["wrong_answer_rate"] is None  # no unanswerable question ran
    assert only_answerable["false_abstain_rate"] == 0.0