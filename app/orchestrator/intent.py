"""Intent routing: does this question go to the knowledge flow, the action flow, or neither?

Cheap rules decide the clear cases without any model call. Everything else costs one small
model call that answers with a single word of JSON.

Routing is a convenience, not a security control. A question sent to the wrong flow cannot do
harm: the knowledge flow only reads documents the user may see, and the action flow only gets
as far as a typed plan that resolve_plan and decide() still judge. So when the router is unsure
or broken (bad reply, provider outage) the answer is always "knowledge", the read-only flow.

This module sees the question text only: no user, no database, no documents.
"""

import json
import re
from dataclasses import dataclass, field

from app.llm.client import LLMResult
from app.llm.fallback import AllProvidersFailed
from app.llm.privacy import question_message
from app.policy.tools import SIM_GROUPS

KNOWLEDGE = "knowledge"
ACTION = "action"
OUT_OF_SCOPE = "out_of_scope"
KINDS = (KNOWLEDGE, ACTION, OUT_OF_SCOPE)

# Fixed text: the question is never echoed back and nothing about it is guessed at.
OUT_OF_SCOPE_MESSAGE = (
    "I can help with IT support: questions about our systems and procedures, and a few "
    "actions such as checking a service, unlocking your account or opening a ticket. "
    "I can't help with this request."
)

SYSTEM_PROMPT = (
    "Classify one IT-support message into exactly one intent:\n"
    "- knowledge: a question about how something works, a policy or a procedure, or a problem "
    "that documentation could answer.\n"
    "- action: a request to DO something: check whether a service or an account is working, "
    "unlock an account, create or update a ticket, or ask for access to a group.\n"
    "- out_of_scope: not about IT support at all, such as small talk or another topic.\n"
    "If you are unsure, choose knowledge.\n"
    'Reply with ONE JSON object and nothing else: {"intent": "knowledge" or "action" or '
    '"out_of_scope"}'
)

_POLITE = r"(?:please\s+)?(?:(?:can|could|would)\s+you\s+)?"
_GROUPS = "|".join(re.escape(g) for g in sorted(SIM_GROUPS))

# Deliberately few and narrow: a rule that is wrong costs more than a model call. First match
# wins, and the how-to rules come first so "how do I unlock my account" stays a knowledge question.
_KNOWLEDGE_RULES = [
    re.compile(r"how\s+(?:do|can|should|would)\s+(?:i|we|you)\b"),
    re.compile(r"how\s+to\b"),
]
_ACTION_STARTS = [
    re.compile(_POLITE + r"unlock\b"),
    re.compile(
        _POLITE + r"(?:create|open|raise|file|log)\s+(?:me\s+)?(?:(?:a|an|new|a\s+new)\s+)?"
        r"(?:support\s+)?ticket\b"
    ),
    re.compile(_POLITE + r"(?:add|post|leave)\s+(?:a\s+)?comment\b.*\bticket\s*#?\d+"),
]
# Naming one of the few requestable groups is what makes a group request unmistakable.
_GROUP_REQUEST = re.compile(rf"\b(?:add me to|access to|join)\b.*\b(?:{_GROUPS})\b")
_SMALL_TALK = re.compile(r"(?:hi|hello|hey|thanks|thank you|thx)\W*")


@dataclass(frozen=True)
class Intent:
    kind: str  # one of KINDS
    source: str  # "rules", "llm", or "fallback" (the model was unusable, so: knowledge)
    llm_calls: list[LLMResult] = field(default_factory=list)


def _normalise(question: str) -> str:
    return " ".join(question.lower().split())


def _by_rules(question: str) -> str | None:
    text = _normalise(question)
    if _SMALL_TALK.fullmatch(text):
        return OUT_OF_SCOPE
    if any(rule.match(text) for rule in _KNOWLEDGE_RULES):
        return KNOWLEDGE
    if any(rule.match(text) for rule in _ACTION_STARTS) or _GROUP_REQUEST.search(text):
        return ACTION
    return None


def _parse(reply: str) -> str | None:
    start, end = reply.find("{"), reply.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        data = json.loads(reply[start : end + 1])
    except ValueError:
        return None
    value = data.get("intent") if isinstance(data, dict) else None
    return value if isinstance(value, str) and value in KINDS else None


def classify_intent(llm, question: str) -> Intent:
    by_rules = _by_rules(question)
    if by_rules is not None:
        return Intent(by_rules, "rules")

    messages = [{"role": "system", "content": SYSTEM_PROMPT}, question_message(question)]
    try:
        result = llm.chat(messages, json_mode=True, max_tokens=40, temperature=0.0)
    except AllProvidersFailed:
        return Intent(KNOWLEDGE, "fallback")  # the knowledge flow has its own degraded mode

    kind = _parse(result.text)
    if kind is None:
        return Intent(KNOWLEDGE, "fallback", [result])
    return Intent(kind, "llm", [result])