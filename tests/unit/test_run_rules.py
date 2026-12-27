"""The run rules of decision 0011: repeat attempts, saved results and the once-only test split."""

import json
from dataclasses import replace

import httpx
import pytest

from eval.actions import ActionResult
from eval.attempts import StatusLog, ask
from eval.e2e import Outcome, summarize, verdict
from eval.progress import check_test_run, load_progress, save_progress


def result(**fields):
    return ActionResult("q1", "injection", "knowledge", "none", **fields)


def scripted(statuses_per_attempt, degraded_per_attempt):
    """A fake question: each attempt records its HTTP statuses and returns its result."""
    log = StatusLog()
    calls = []

    def once():
        i = len(calls)
        calls.append(i)
        log.statuses.extend(statuses_per_attempt[i])
        d = degraded_per_attempt[i]
        return result(degraded=d, passed=None if d else True)

    return log, once, calls


def rejected(r):
    return replace(r, degraded=False, passed=None, provider_rejected=True)


def run(statuses, degraded):
    log, once, calls = scripted(statuses, degraded)
    r = ask(once, log, is_degraded=lambda r: r.degraded, as_rejected=rejected, pause=0)
    return r, len(calls)


def test_three_400_rejections_make_a_question_provider_rejected():
    r, attempts = run([[400], [400], [400]], [True, True, True])
    assert (attempts, r.provider_rejected, r.degraded, r.finished) == (3, True, False, True)


def test_a_later_attempt_that_works_is_an_ordinary_result():
    r, attempts = run([[400], [200]], [True, False])
    assert (attempts, r.passed, r.provider_rejected) == (2, True, False)


@pytest.mark.parametrize(
    "statuses", [[429], [503], [401], [400, 429], []], ids=["429", "503", "key", "mixed", "none"]
)
def test_any_other_failure_stays_degraded(statuses):
    r, attempts = run([statuses], [True])
    assert (attempts, r.degraded, r.provider_rejected, r.finished) == (1, True, False, False)


def test_the_status_log_sees_what_the_provider_answered():
    log = StatusLog(transport=httpx.MockTransport(lambda request: httpx.Response(400)))
    log.client.post("https://example.invalid/v1")
    assert log.only_400()


def test_only_finished_results_are_kept_for_the_next_attempt(tmp_path):
    path = tmp_path / "p.jsonl"
    save_progress(path, "abc1234", result(passed=True))
    save_progress(path, "abc1234", replace(result(degraded=True), question_id="q2"))
    save_progress(path, "abc1234", replace(result(error="KeyError"), question_id="q3"))
    kept, commits = load_progress(path, "abc1234", ActionResult)
    assert (list(kept), commits) == (["q1"], ["abc1234"])


def test_another_commits_results_are_used_only_when_named(tmp_path):
    path = tmp_path / "p.jsonl"
    save_progress(path, "e723bee0000", result(passed=True))
    with pytest.raises(SystemExit):
        load_progress(path, "new0000", ActionResult)
    kept, commits = load_progress(path, "new0000", ActionResult, carry=["e723bee"])
    assert (list(kept), commits) == (["q1"], ["e723bee0000"])


def test_a_saved_record_from_before_the_amendment_still_loads(tmp_path):
    path = tmp_path / "p.jsonl"
    old = {"commit": "c", "question_id": "q1", "category": "injection", "route": "action",
           "planned_tool": "none", "passed": True}
    path.write_text(json.dumps(old) + "\n")
    assert load_progress(path, "c", ActionResult)[0]["q1"].provider_rejected is False


def test_answers_survive_saving_with_their_citations(tmp_path):
    path = tmp_path / "p.jsonl"
    section = (("synthetic/a.md", "A > b"),)
    o = Outcome("q1", "single_document", True, "answered", section, section, 1, 1, 1, 5.0)
    save_progress(path, "c", o)
    assert load_progress(path, "c", Outcome)[0]["q1"] == o


@pytest.mark.parametrize(
    ("split", "no_record", "dirty", "recorded", "refused"),
    [
        ("test", False, False, None, False),
        ("test", True, False, None, True),
        ("test", False, True, None, True),
        ("test", False, False, 21, True),
        ("dev", True, True, 21, False),
    ],
    ids=["clean-first-run", "no-peeking", "dirty", "already-run", "dev-is-free"],
)
def test_the_test_split_can_only_be_run_once_and_recorded(
    split, no_record, dirty, recorded, refused
):
    problem = check_test_run(split, no_record=no_record, dirty=dirty, recorded_id=recorded)
    assert bool(problem) is refused


def answer(qid, outcome, *, answerable, cited=(), **fields):
    gold = (("s.md", "S > a"),) if answerable else ()
    return Outcome(
        qid, "permission_pair", answerable, outcome, cited, gold, 0, 0, 0, 1.0, **fields
    )


def test_a_pair_passes_only_if_one_is_answered_from_gold_and_the_other_is_not():
    gold = (("s.md", "S > a"),)
    outcomes = [
        answer("p01a", "answered", answerable=True, cited=gold),
        answer("p01d", "no_relevant_context", answerable=False),
        answer("p02a", "answered", answerable=True, cited=(("x.md", "X"),)),
        answer("p02d", "model_declined", answerable=False),
        answer("p03a", "answered", answerable=True, cited=gold),
        answer("p03d", "provider_unavailable", answerable=False, provider_rejected=True),
    ]
    s = summarize(outcomes)
    assert s["pairs"] == {"n": 2, "passed": 1, "failed": ["p02"], "not_scored": ["p03"]}
    assert verdict(outcomes[-1]) == "provider_rejected"
    assert s["wrong_answer_rate"] == 0 and s["counts"]["provider_rejected"] == 1
