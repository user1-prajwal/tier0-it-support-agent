import math

import pytest

from app.retrieval.gate import gate_passes
from eval.gate_tuning import auc, choose_threshold, pick_signal

NO_SCORE = -math.inf  # a question that retrieved nothing has no score: it must always abstain


def test_gate_passes_only_at_or_above_the_threshold_and_never_without_a_score():
    assert gate_passes(2.0, threshold=2.0) is True  # the boundary answers
    assert gate_passes(1.99, threshold=2.0) is False
    assert gate_passes(None, threshold=-100.0) is False  # nothing retrieved: always abstain


def test_auc_is_the_chance_an_answerable_question_outscores_an_unanswerable_one():
    assert auc([0.9, 0.4], [0.5, 0.1]) == 0.75  # 3 of the 4 pairs are ordered correctly
    assert auc([3, 4], [1, 2]) == 1.0 and auc([1, 2], [3, 4]) == 0.0
    assert auc([1, 1], [1, 1]) == 0.5  # ties count half, so a useless signal scores 0.5


def test_separable_scores_put_the_threshold_between_the_two_groups():
    choice = choose_threshold(answerable=[5, 6, 7, 8], unanswerable=[1, 2, 3])
    assert 3 < choice.threshold <= 5
    assert (choice.abstention_accuracy, choice.false_abstain_rate) == (1.0, 0.0)


def test_false_abstain_budget_is_respected_even_if_it_costs_abstention_accuracy():
    answerable = [4, 5, 6, 7, 8, 9, 10, 11, 12, 13]
    unanswerable = [1, 2, 3, 8.5]  # 8.5 looks like an answerable question
    strict = choose_threshold(answerable, unanswerable, max_false_abstain=0.10)
    assert strict.false_abstain_rate <= 0.10
    assert strict.threshold < 4 and strict.false_abstain_rate == 0.0  # tie: fewest false abstains
    assert strict.abstention_accuracy == 0.75  # rejecting 8.5 would abstain on 5 of 10 answerable
    loose = choose_threshold(answerable, unanswerable, max_false_abstain=0.50)
    assert loose.abstention_accuracy == 1.0 and loose.false_abstain_rate <= 0.50


def test_a_question_with_no_retrieved_chunks_is_always_rejected_and_cannot_break_the_search():
    choice = choose_threshold([5, 6, 7], [NO_SCORE, 1, 2])
    assert choice.abstention_accuracy == 1.0 and math.isfinite(choice.threshold)
    with pytest.raises(ValueError):
        choose_threshold([], [1, 2])
        
def test_signal_choice_follows_the_pre_registered_rule():
    assert pick_signal(0.80, 0.84) == "rerank"  # dense is better, but not by the 0.05 margin
    assert pick_signal(0.80, 0.85) == "dense"  # exactly the margin counts as clearly better
    assert pick_signal(0.90, 0.60) == "rerank"  # rerank better: keep it
    assert pick_signal(0.70, 0.70) == "rerank"  # tie: rerank is already computed anyway