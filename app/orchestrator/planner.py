"""The planner: one model call that turns a request into a typed plan (BRIEF section 8).

The model is told what the tools are and is given the user's own words. It is NOT told who the
user is: no email, id, role or groups, and no retrieved document text. It cannot be, because the
only inputs of plan_action are the model and the question. "self" stands for the person asking;
code swaps in the real name later (resolve_plan), and decide() judges the result.

The reply is a proposal. This module only gets it parsed. A reply that is not a valid plan gets
ONE repair attempt, and the repair message names the error kinds but never repeats what the
model wrote. These calls are never cached: the caller passes the plain client, not a cached one.
"""

from dataclasses import dataclass, field

from app.llm.client import LLMResult
from app.llm.fallback import AllProvidersFailed
from app.llm.privacy import question_message
from app.policy.plans import TICKET_CATEGORIES, InvalidPlan, parse_plan
from app.policy.tools import SIM_GROUPS

# The tool lines are written by hand so the model gets short, clear descriptions. A unit test
# fails if a tool, group or category is missing here.
SYSTEM_PROMPT = (
    "You turn ONE IT-support request into ONE tool call.\n"
    'Reply with ONE JSON object and nothing else: {"tool": "<name>", "args": {...}, '
    '"reason": "<one short sentence>"}\n'
    "Tools:\n"
    '- check_service_status {"service": "<service name in lowercase, for example vpn>"}: '
    "is a company service working?\n"
    '- get_account_status {"username": "self"}: is an account active or locked?\n'
    '- create_ticket {"summary": "<short title>", "description": "<details>", '
    f'"category": one of {", ".join(TICKET_CATEGORIES)}}}: open a support ticket.\n'
    '- update_ticket {"ticket_id": <whole number>, "comment": "<text>"}: add a comment to a '
    "ticket.\n"
    '- unlock_account {"username": "self"}: unlock a locked account.\n'
    f'- request_group_access {{"sim_group": one of {", ".join(sorted(SIM_GROUPS))}}}: '
    "ask for access to a group.\n"
    '- none {}: no tool above fits, or the request lacks details you need.\n'
    "Rules:\n"
    '- Write "self" as the username when the person means their own account or names none.\n'
    "- Use another account name only if the request itself names it. Never invent names, "
    "ticket numbers or services.\n"
    "- You only propose. Whether anything runs is decided elsewhere, so never say it has "
    "been done."
)

MAX_TOKENS = 700  # room for a long ticket description


@dataclass(frozen=True)
class PlanResult:
    outcome: str  # "planned" | "invalid_plan" | "provider_unavailable"
    plan: object | None = None  # a parsed plan (app.policy.plans.Plan) when outcome is "planned"
    llm_calls: list[LLMResult] = field(default_factory=list)
    error: str | None = None  # error kinds for the run trace, never the model's own text


def plan_action(llm, question: str) -> PlanResult:
    base = [{"role": "system", "content": SYSTEM_PROMPT}, question_message(question)]
    messages = base
    calls: list[LLMResult] = []
    problem = ""
    for _attempt in range(2):  # the first try plus one repair, never more
        try:
            result = llm.chat(messages, json_mode=True, max_tokens=MAX_TOKENS, temperature=0.0)
        except AllProvidersFailed as exc:
            return PlanResult("provider_unavailable", None, calls, str(exc))
        calls.append(result)
        try:
            return PlanResult("planned", parse_plan(result.text), calls)
        except InvalidPlan as exc:
            problem = str(exc)
        messages = [
            *base,
            {
                "role": "user",
                "content": f"Your previous reply was not a valid plan: {problem}. "
                "Reply again with ONE corrected JSON object only.",
            },
        ]
    return PlanResult("invalid_plan", None, calls, problem)