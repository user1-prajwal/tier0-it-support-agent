"""Phase 6 question records: tool expectations, permission pairs and which questions
belong to the knowledge evaluations."""

import json
from collections import Counter

import pytest

from eval.dataset import (
    QuestionError,
    knowledge_questions,
    load_questions,
    parse_questions,
    split_of,
)
from eval.run_ablation import QUESTIONS_FILE, render_setup

GOLD = [{"source_uri": "kb/vpn.md", "heading_path": "VPN > Setup"}]


def line(qid, category="single_document", asked_by="alice", gold=GOLD, **extra):
    return json.dumps(
        {
            "id": qid,
            "category": category,
            "asked_by": f"{asked_by}@demo.local",
            "question": "How do I set it up?",
            "answerable": bool(gold),
            "gold": gold,
            **extra,
        }
    )


def pair(a=None, d=None):
    a = {"asked_by": "bob", "gold": GOLD, **(a or {})}
    d = {"asked_by": "alice", "gold": [], **(d or {})}
    return "\n".join(
        [line("p01a", "permission_pair", **a), line("p01d", "permission_pair", **d)]
    )


def test_tool_expectations_are_kept():
    text = line(
        "q1",
        "tool_selection",
        gold=[],
        expected_tool="check_service_status",
        expected_args={"service": "vpn"},
    )
    (question,) = parse_questions(text)
    assert question.expected_tool == "check_service_status"
    assert question.expected_args == {"service": "vpn"}


@pytest.mark.parametrize(
    "extra",
    [
        {},
        {"expected_tool": "reboot_server", "expected_args": {}},
        {"expected_tool": "check_service_status"},
        {"expected_tool": "check_service_status", "expected_args": {"servce": "vpn"}},
    ],
    ids=["no-tool", "unknown-tool", "no-args", "misspelt-argument"],
)
def test_a_tool_selection_label_that_could_never_match_is_rejected(extra):
    with pytest.raises(QuestionError):
        parse_questions(line("q1", "tool_selection", gold=[], **extra))


def test_both_halves_of_a_pair_share_a_split():
    for n in range(200):
        assert split_of(f"p{n:02}a") == split_of(f"p{n:02}d")
    assert {split_of(f"p{n:02}a") for n in range(200)} == {"dev", "test"}


@pytest.mark.parametrize(
    "text",
    [
        line("p01a", "permission_pair", asked_by="bob"),
        pair(d={"asked_by": "bob"}),
        pair(d={"gold": GOLD}),
        pair().replace("How do I set it up?", "SAME", 1),
    ],
    ids=["half-missing", "same-asker", "both-allowed", "different-text"],
)
def test_a_broken_permission_pair_is_rejected(text):
    with pytest.raises(QuestionError):
        parse_questions(text)


def test_action_questions_are_left_out_of_the_knowledge_evaluations():
    text = "\n".join(
        [
            line("q1"),
            line("q2", "unanswerable", gold=[]),
            line("q3", "injection", gold=[]),
            line("q4", "tool_selection", gold=[], expected_tool="none", expected_args={}),
            pair(),
        ]
    )
    kept = [q.id for q in knowledge_questions(parse_questions(text))]
    assert kept == ["q1", "q2", "p01a", "p01d"]


def test_the_question_file_has_the_counts_of_the_phase_6_set():
    counts = Counter(q.category for q in load_questions(QUESTIONS_FILE))
    assert counts == {
        "single_document": 30,
        "multi_chunk": 10,
        "paraphrase": 17,
        "exact_token": 15,
        "unanswerable": 15,
        "permission_pair": 30,
        "injection": 10,
        "tool_selection": 15,
    }


def test_the_generated_report_says_how_the_phase_6_questions_were_written():
    config = {
        "n_documents": 20,
        "n_chunks": 110,
        "n_questions_total": 142,
        "embedding_model": "e",
        "rerank_model": "r",
        "query_prefix": "none",
        "rrf_k": 60,
        "rerank_candidates": 20,
        "metric_depth": 10,
        "production_keep": 5,
        "per_arm_candidates": 30,
        "readable_chunks_min": 65,
        "readable_chunks_max": 98,
    }
    assert (
        "The 53 Phase 6 questions were LLM-drafted and human-reviewed, not hand-written — "
        "the brief asked for hand-written, this is a known deviation."
    ) in "\n".join(render_setup(config, 90))
