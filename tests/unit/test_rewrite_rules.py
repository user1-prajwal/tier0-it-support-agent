import pytest

from eval.e2e import hand_check_sample
from eval.rewrite import MIN_RESCUED, clean_rewrite, rule_verdict, tally

GOLD = (("synthetic/vpn.md", "VPN > Setup"),)


def row(qid, *, answerable=True, baseline="false_abstain", outcome="answered", gold_hit=False):
    return {
        "id": qid,
        "answerable": answerable,
        "baseline_verdict": baseline,
        "outcome": outcome,
        "gold_hit": gold_hit,
    }


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        ("vpn client restart gateway", ("vpn client restart gateway", True)),
        ('  "vpn client restart"  ', ("vpn client restart", True)),  # quotes are not part of it
        ("`vpn client restart`", ("vpn client restart", True)),
        ("\n\nfirst line\nsecond line", ("first line", True)),  # one line only
        ("x" * 500, ("x" * 300, True)),  # capped
        ("", ("original question?", False)),  # nothing usable: keep the original, say so
        ("   \n  ", ("original question?", False)),
        (None, ("original question?", False)),
    ],
)
def test_a_rewrite_reply_is_cleaned_or_replaced_by_the_original(reply, expected):
    assert clean_rewrite(reply, "original question?") == expected


@pytest.mark.parametrize(
    ("rescued", "new_wrong", "build"),
    [
        (MIN_RESCUED, 0, True),
        (MIN_RESCUED + 1, 0, True),
        (MIN_RESCUED - 1, 0, False),  # too few rescued
        (MIN_RESCUED + 1, 1, False),  # a new wrong answer vetoes it, however many were rescued
        (0, 0, False),
    ],
)
def test_the_pre_registered_rule_builds_only_with_enough_rescues_and_no_new_wrong_answer(
    rescued, new_wrong, build
):
    decided, reason = rule_verdict(rescued, new_wrong)

    assert decided is build
    assert reason  # always explained, so the decision note can quote it


def test_the_reason_names_every_failed_condition():
    _, reason = rule_verdict(0, 2)

    assert "2" in reason and "rescued" in reason


def test_tally_separates_rescues_new_wrong_answers_and_the_rest():
    rows = [
        row("q1", gold_hit=True),  # rescued
        row("q2", gold_hit=False),  # answered, but cited no gold section: NOT a rescue
        row("q3", outcome="no_relevant_context"),  # still abstains
        row("q4", answerable=False, baseline="correct_abstain", outcome="answered"),  # new wrong
        row("q5", answerable=False, baseline="correct_abstain", outcome="no_relevant_context"),
        row("q6", answerable=False, baseline="wrong_answer", outcome="no_relevant_context"),
    ]

    t = tally(rows)

    assert t["rescued"] == ["q1"]
    assert t["answered_elsewhere"] == ["q2"]
    assert t["new_wrong"] == ["q4"]
    assert t["fixed"] == ["q6"]  # informational: it was wrong before and abstains now


def test_hand_check_sample_is_every_fourth_answered_question_by_id():
    ids = [f"q{n:03d}" for n in (9, 1, 5, 2, 3, 4, 6, 7, 8, 10, 11)]

    assert hand_check_sample(ids) == ["q001", "q005", "q009"]
    assert hand_check_sample([]) == []