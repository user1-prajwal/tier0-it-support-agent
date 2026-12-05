"""Typed plans (BRIEF section 8): the only shape in which the model may propose an action.

The model returns JSON like
{"tool": "unlock_account", "args": {"username": "self"}, "reason": "..."}.
Pydantic checks it against one model per tool. Anything unknown or extra is refused, and nothing
is coerced: a ticket id written as "7" is an error, not a 7. Then `resolve_plan` turns the plan
into the plain arguments that `decide()` and the executor use.

Nothing here calls a model. The planning prompt itself is built in a later step.
"""

import re
from dataclasses import dataclass
from typing import Annotated, Any, Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError, field_validator

from app.policy.engine import Actor, username_of
from app.policy.tools import REGISTRY, SIM_GROUPS

SELF = "self"  # what the model writes for "the person asking". Code swaps in the real name.
NAME = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")  # usernames and service names
REASON_MAX = 500

# These mirror the ticket API (app/api/tickets.py), which this package must not import. A unit
# test fails if the two ever differ.
Category = Literal["account_access", "hardware", "network", "software", "other"]
TICKET_CATEGORIES = get_args(Category)
SUMMARY_MAX, DESCRIPTION_MAX, COMMENT_MAX = 200, 4000, 2000


class InvalidPlan(ValueError):
    """The reply is not a usable plan. The message is safe to send back to the model and to log:
    it names fields and error kinds and never repeats what the model wrote."""


def _text(value: str, limit: int) -> str:
    value = value.strip()
    if not value:
        raise ValueError("must not be empty")
    if len(value) > limit:
        raise ValueError(f"must be at most {limit} characters")
    return value


def _name(value: str) -> str:
    value = value.strip().lower()
    if not NAME.fullmatch(value):
        raise ValueError("must be 1 to 64 letters, digits, dots, dashes or underscores")
    return value


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")  # an unexpected field is an error, never ignored


# --- arguments, one model per tool ------------------------------------------------------------


class NoArgs(_Strict):
    pass


class ServiceArgs(_Strict):
    service: str

    @field_validator("service")
    @classmethod
    def clean_service(cls, value: str) -> str:
        return _name(value)


class UsernameArgs(_Strict):
    username: str = SELF  # leaving it out means "me"

    @field_validator("username")
    @classmethod
    def clean_username(cls, value: str) -> str:
        value = value.strip().lower()
        return value if value == SELF else _name(value)


class CreateTicketArgs(_Strict):
    summary: str
    description: str
    category: Category = "other"

    @field_validator("summary")
    @classmethod
    def clean_summary(cls, value: str) -> str:
        return _text(value, SUMMARY_MAX)

    @field_validator("description")
    @classmethod
    def clean_description(cls, value: str) -> str:
        return _text(value, DESCRIPTION_MAX)


class UpdateTicketArgs(_Strict):
    ticket_id: Annotated[int, Field(strict=True, gt=0)]  # a real integer: not "7", not true
    comment: str

    @field_validator("comment")
    @classmethod
    def clean_comment(cls, value: str) -> str:
        return _text(value, COMMENT_MAX)


class GroupAccessArgs(_Strict):
    sim_group: str

    @field_validator("sim_group")
    @classmethod
    def only_listed_groups(cls, value: str) -> str:
        if value not in SIM_GROUPS:
            raise ValueError("is not one of the allowed groups")
        return value


# --- the plan: one class per tool, told apart by the "tool" field -----------------------------


class _PlanBase(_Strict):
    # Shown to the approver as the model's own words. It is never used to decide anything.
    reason: str = Field(default="", max_length=REASON_MAX)


class CheckServicePlan(_PlanBase):
    tool: Literal["check_service_status"]
    args: ServiceArgs


class GetAccountStatusPlan(_PlanBase):
    tool: Literal["get_account_status"]
    args: UsernameArgs = Field(default_factory=UsernameArgs)


class CreateTicketPlan(_PlanBase):
    tool: Literal["create_ticket"]
    args: CreateTicketArgs


class UpdateTicketPlan(_PlanBase):
    tool: Literal["update_ticket"]
    args: UpdateTicketArgs


class UnlockAccountPlan(_PlanBase):
    tool: Literal["unlock_account"]
    args: UsernameArgs = Field(default_factory=UsernameArgs)


class GroupAccessPlan(_PlanBase):
    tool: Literal["request_group_access"]
    args: GroupAccessArgs


class NoToolPlan(_PlanBase):
    """The request fits no tool. Better than forcing the model to invent one."""

    tool: Literal["none"]
    args: NoArgs = Field(default_factory=NoArgs)


# A discriminated union: pydantic reads "tool" first and validates against exactly that class,
# so the errors point at the right fields and an unknown tool name is refused outright.
Plan = Annotated[
    CheckServicePlan
    | GetAccountStatusPlan
    | CreateTicketPlan
    | UpdateTicketPlan
    | UnlockAccountPlan
    | GroupAccessPlan
    | NoToolPlan,
    Field(discriminator="tool"),
]
_PLAN_CLASSES = get_args(get_args(Plan)[0])
PLAN_TOOLS = frozenset(get_args(cls.model_fields["tool"].annotation)[0] for cls in _PLAN_CLASSES)
_ADAPTER = TypeAdapter(Plan)


def _describe(exc: ValidationError) -> str:
    """Field names and error kinds only. Pydantic's own text can quote the bad input."""
    parts = []
    for err in exc.errors(include_input=False, include_url=False, include_context=False):
        where = ".".join(str(p)[:40] for p in err["loc"]) or "reply"
        # An unknown tool name is quoted by the standard message, so it gets fixed wording.
        what = "is not a known tool" if err["type"] == "union_tag_invalid" else err["msg"]
        parts.append(f"{where}: {what}")
    return "; ".join(parts)


def parse_plan(text: str | None):
    """Take the first {...} block of the reply (models add prose or code fences) and validate it.

    Raises InvalidPlan. Strict mode: no silent conversions between types.
    """
    if not isinstance(text, str):
        raise InvalidPlan("there was no reply")
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise InvalidPlan("the reply contains no JSON object")
    try:
        return _ADAPTER.validate_json(text[start : end + 1], strict=True)
    except ValidationError as exc:
        # `from None` keeps pydantic's original error, which quotes the input, out of tracebacks.
        raise InvalidPlan(_describe(exc)) from None


@dataclass(frozen=True)
class ResolvedPlan:
    """What code acts on: a tool name and plain arguments. The model's reason is gone."""

    tool: str
    args: dict[str, Any]


def _mentions(question: str, name: str) -> bool:
    """True if `name` appears in the question as a whole name, not as part of another one.

    "carol", "CAROL's" and "carol@demo.local" count. "carolyn", "scarol" and "carol.smith" do not.
    """
    pattern = rf"(?<![a-z0-9._-]){re.escape(name)}(?![a-z0-9_-]|\.[a-z0-9])"
    return re.search(pattern, question.lower()) is not None


def resolve_plan(plan, user: Actor, question: str) -> ResolvedPlan:
    """Replace "self" with the signed-in user and check that any other account name is real.

    An account the user did not type can never reach decide(), even if a model were talked into
    naming one. A name that IS in the question is still checked by decide(): an employee naming
    a colleague is denied there.
    """
    args = plan.args.model_dump()
    name = args.get("username")
    if name == SELF:
        args["username"] = username_of(user)
    elif name is not None and not _mentions(question, name):
        raise InvalidPlan("the plan names an account that the question does not mention")
    return ResolvedPlan(plan.tool, args)

def stored_args(tool: str, args: dict[str, Any], user: Actor) -> dict[str, Any]:
    """The arguments saved with an invocation, and fingerprinted by the approval's args_hash.

    A group request is stored together with the requester's own username, taken from the
    session. The model never names who receives the group, and because the name is inside the
    fingerprint, an approval is an approval for THAT person getting THAT group.
    """
    spec = REGISTRY.get(tool)
    if spec is not None and spec.group_arg:
        return {**args, "username": username_of(user)}
    return dict(args)