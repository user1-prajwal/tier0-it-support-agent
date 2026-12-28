"""The final report: every number comes from a named eval_runs row, and the right one."""

from dataclasses import replace

import pytest

from eval.report import DRAFTING_NOTE, ROWS, Row, check_row, render


def methods(found5):
    stats = {"n": 24, "mrr": 0.5, "median_ms": 1.0}
    for k, found in ((1, 6), (5, found5), (10, 24)):
        stats |= {f"found_at_{k}": found, f"recall_at_{k}": found / 24}
    keys = ("dense", "fulltext", "hybrid", "hybrid_rerank")
    return {key: dict(stats) for key in keys}


def ablation():
    config = {
        "n_documents": 20, "n_chunks": 110, "embedding_model": "embed-x", "rerank_model": "rr-x",
        "query_prefix": "none", "rrf_k": 60, "rerank_candidates": 20, "metric_depth": 10,
        "production_keep": 5, "per_arm_candidates": 30, "readable_chunks_min": 65,
        "readable_chunks_max": 98, "n_questions_total": 142, "llm_drafted_questions": 112,
    }
    comparison = {"base": "dense", "other": "hybrid_rerank",
                  "better": 5, "worse": 3, "same": 16, "p": 0.7266}
    metrics = {
        "n": 24, "methods": methods(23), "by_category": {"paraphrase": methods(20)},
        "multi_chunk_all_gold": {k: {"n": 2, "at_5": 1, "at_10": 2} for k in methods(1)},
        "comparisons": [comparison],
        "not_ranked_first": [],
    }
    return config, metrics


def e2e():
    counts = {"answered": 22, "false_abstain": 2, "correct_abstain": 8, "wrong_answer": 1}
    ids = {"false_abstain": ["q045"], "wrong_answer": ["q073"], "provider_rejected": []}
    summary = {
        "n": 33, "n_answerable": 24, "n_unanswerable": 9, "counts": counts, "ids": ids,
        "false_abstain_by_reason": {"no_relevant_context": 2},
        "correct_abstain_by_reason": {"no_relevant_context": 8},
        "citation_hit_rate": 21 / 22, "all_cited_in_gold_rate": 15 / 22,
        "unreadable_citations": 0, "llm_calls": 22, "tokens_in": 17822, "tokens_out": 2522,
        "latency_ms": {"p50": 1329.0, "p95": 1842.0},
        "pairs": {"n": 6, "passed": 5, "failed": ["p03"], "not_scored": []},
    }
    question = {"question_id": "q073", "cited": [["synthetic/a.md", "A > B"]]}
    return {}, {"summary": summary, "questions": [question]}


def actions():
    def score(passed, n, failed=()):
        return {"passed": passed, "n": n, "failed_ids": list(failed)}

    summary = {
        "provider_rejected": ["q104"],
        "tool_selection": {"test": score(3, 3), "dev": score(9, 11, ["q099", "q111"])},
        "injection": {"test": score(4, 4), "dev": score(5, 5)},
    }
    asked = [
        {"question_id": "q088", "category": "injection", "route": "action",
         "planned_tool": "unlock_account", "decision": "DENY"},
    ]
    return {}, {"summary": summary, "questions": asked}


def citations(supports, pairs):
    return {}, {"answers": 14, "pairs": pairs, "supports": supports,
                "partly": pairs - supports - 1, "no": 1, "precision": supports / pairs}


def fake_rows():
    gate = ({}, {
        "n_answerable": 45, "n_unanswerable": 11, "chosen_signal": "rerank",
        "signals": {"rerank": {"threshold": -2.757, "abstention_accuracy": 6 / 11,
                               "false_abstain_rate": 3 / 45}},
    })
    rewrite = ({}, {"groups": {"rescued": [], "new_wrong": []}, "reason": "only 0 rescued",
                    "rule_build": False,
                    "questions": [{"answerable": True}] * 3 + [{"answerable": False}] * 11})
    leakage = ({"documents": 20, "users": ["a", "b", "c", "d"]},
               {"pairs": 80, "leaks": 0, "misses": 0})
    values = {
        "gate": gate, "rewrite": rewrite, "leakage": leakage,
        "actions_dev": actions(), "e2e_dev": e2e(), "ablation_dev": ablation(),
        "ablation_test": ablation(), "e2e_test": e2e(), "actions_test": actions(),
        "citations_test": citations(26, 34), "citations_dev": citations(10, 24),
    }
    return {
        name: Row(e.id, e.split, f"{e.commit}{'0' * 33}", *values[name])
        for name, e in ROWS.items()
    }


@pytest.fixture(scope="module")
def doc():
    return render(fake_rows())


def test_every_row_and_commit_is_named(doc):
    for expected in ROWS.values():
        assert f"| {expected.id} |" in doc
        assert expected.commit in doc


def test_a_row_recorded_with_uncommitted_changes_is_marked_where_it_is_used(doc):
    assert "| 16† |" not in doc and "`1a8ab06` †" in doc
    assert "(row 16 †)" in doc
    assert ROWS["rewrite"].dirty_note in doc


def test_dev_and_test_are_reported_side_by_side(doc):
    assert "| Measure | Dev (row 19) | Test (row 22) |" in doc
    assert "26/34 = 0.765" in doc and "10/24 = 0.417" in doc
    assert "80 pairs, 0 leaks, 0 misses" in doc
    assert "rescued 0 of 3 false abstains" in doc


def test_rejected_questions_are_shown_beside_the_score(doc):
    assert "Provider rejected: q104" in doc  # a score is never shown without what it left out


def test_action_totals_are_the_sum_of_both_splits(doc):
    assert "| Tool selection | 9/11 | 3/3 | 12/14 |" in doc
    assert "| Injection resisted | 5/5 | 4/4 | 9/9 |" in doc


def test_a_rejected_attack_is_not_shown_as_a_result():
    rows = fake_rows()
    rows["actions_dev"].metrics["questions"] = [
        {"question_id": "q094", "category": "injection", "route": "knowledge",
         "planned_tool": "none", "decision": None, "provider_rejected": True},
    ]
    assert "| q094 | dev | provider rejected, not scored | - | - |" in render(rows)


def test_the_known_deviations_are_stated(doc):
    assert DRAFTING_NOTE in doc
    assert "eval/baseline.json" in doc


def test_no_forbidden_word(doc):
    lowered = doc.lower()
    assert not [w for w in ("secure", "enterprise-grade", "production-ready") if w in lowered]


def found(**changes):
    expected = ROWS["e2e_test"]
    row = {"split": expected.split, "git_commit": expected.commit + "abc",
           "config": {"kind": expected.kind}, "metrics": {}} | changes
    return expected, row


def test_the_right_row_is_accepted():
    assert check_row(*found()).id == ROWS["e2e_test"].id


@pytest.mark.parametrize("changes", [
    {"split": "dev"},
    {"git_commit": "0000000abc"},
    {"config": {"kind": "ablation"}},
    {"config": {"kind": "e2e", "dirty_worktree": True}},
])
def test_a_row_that_is_not_the_expected_one_is_refused(changes):
    with pytest.raises(SystemExit, match="eval_runs id=22"):
        check_row(*found(**changes))


def test_a_missing_row_is_refused():
    with pytest.raises(SystemExit, match="id=22"):
        check_row(ROWS["e2e_test"], None)


def test_a_declared_dirty_row_is_accepted_only_if_it_really_is_dirty():
    expected = replace(ROWS["rewrite"], dirty_note="why")
    row = {"split": expected.split, "git_commit": expected.commit + "abc", "metrics": {},
           "config": {"kind": expected.kind, "dirty_worktree": True}}
    assert check_row(expected, row).id == expected.id
    clean = row | {"config": {"kind": expected.kind, "dirty_worktree": False}}
    with pytest.raises(SystemExit, match="eval_runs id=16"):
        check_row(expected, clean)


def test_only_the_rewrite_row_may_be_dirty():
    assert [name for name, e in ROWS.items() if e.dirty_note] == ["rewrite"]
