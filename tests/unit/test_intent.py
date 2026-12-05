"""Intent routing: which flow does a question go to?

Routing is only a convenience. A wrong route can never run a tool, because every action still
goes through a typed plan, resolve_plan and decide(). So the failure rule is simple: whenever
the router is unsure or broken, the question goes to the read-only knowledge flow.
"""

import json

import pytest

from app.llm.fake import FakeLLM
from app.llm.fallback import AllProvidersFailed
from app.orchestrator.intent import (
    ACTION,
    KNOWLEDGE,
    OUT_OF_SCOPE,
    classify_intent,
)

# The script is empty on purpose: a rule must decide without calling the model, and a call
# with nothing scripted raises AssertionError.
RULE_CASES = [
    ("How do I restart the vpn client?", KNOWLEDGE),
    ("how can I reset my password", KNOWLEDGE),
    ("How do I unlock my account?", KNOWLEDGE),  # mentions an action word, still a how-to
    ("how to create a ticket", KNOWLEDGE),
    ("Unlock my account", ACTION),
    ("please unlock bob", ACTION),
    ("Can you unlock my account?", ACTION),
    ("Create a ticket: my laptop will not boot", ACTION),
    ("open a ticket for the broken monitor", ACTION),
    ("Add a comment to ticket 12 saying it is still broken", ACTION),
    ("Add me to vpn-users", ACTION),
    ("hello", OUT_OF_SCOPE),
    ("Thanks!", OUT_OF_SCOPE),
]


@pytest.mark.parametrize(("question", "expected"), RULE_CASES)
def test_clear_cases_are_decided_by_rules_without_a_model_call(question, expected):
    llm = FakeLLM([])

    intent = classify_intent(llm, question)

    assert intent.kind == expected
    assert intent.source == "rules"
    assert llm.calls == []
    assert intent.llm_calls == []


@pytest.mark.parametrize("kind", [KNOWLEDGE, ACTION, OUT_OF_SCOPE])
def test_an_unclear_question_goes_to_the_model_which_answers_with_one_word_of_json(kind):
    llm = FakeLLM([json.dumps({"intent": kind})])

    intent = classify_intent(llm, "my vpn keeps dropping every ten minutes")

    assert (intent.kind, intent.source) == (kind, "llm")
    assert len(intent.llm_calls) == 1


def test_the_model_sees_only_the_instructions_and_the_users_own_words():
    llm = FakeLLM([json.dumps({"intent": "knowledge"})])

    classify_intent(llm, "my vpn keeps dropping every ten minutes")

    (call,) = llm.calls
    system, question = call["messages"]
    assert system["role"] == "system"
    assert "@" not in system["content"]  # no email or any identity is part of the instructions
    assert question == {
        "role": "user",
        "content": "my vpn keeps dropping every ten minutes",
        "user_authored": True,  # so the privacy layer redacts it for external providers
    }
    assert call["json_mode"] is True
    assert call["temperature"] == 0.0


@pytest.mark.parametrize(
    "reply",
    [
        "I think this is an action",  # not JSON
        json.dumps({"intent": "delete_everything"}),  # not one of the three
        json.dumps({"intent": ["action"]}),  # wrong type
        json.dumps({"kind": "action"}),  # wrong key
        "",
    ],
)
def test_a_reply_that_is_not_a_valid_intent_falls_back_to_knowledge(reply):
    llm = FakeLLM([reply])

    intent = classify_intent(llm, "my vpn keeps dropping every ten minutes")

    assert (intent.kind, intent.source) == (KNOWLEDGE, "fallback")
    assert len(llm.calls) == 1  # no retry: one more call is not worth it for a routing hint


def test_a_provider_outage_falls_back_to_knowledge_instead_of_failing_the_request():
    llm = FakeLLM([AllProvidersFailed(["groq: timeout"])])

    intent = classify_intent(llm, "my vpn keeps dropping every ten minutes")

    assert (intent.kind, intent.source) == (KNOWLEDGE, "fallback")
    assert intent.llm_calls == []


def test_an_unexpected_error_is_not_swallowed():
    llm = FakeLLM([RuntimeError("bug")])

    with pytest.raises(RuntimeError):
        classify_intent(llm, "my vpn keeps dropping every ten minutes")