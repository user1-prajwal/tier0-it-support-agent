"""Typed plans (BRIEF section 8): what the model may propose, and how code reads it.

The model returns JSON. Pydantic checks it against one model per tool. Code then replaces the
literal "self" with the signed-in user and checks that any other account name really appears in
the user's own question. Nothing here asks a model anything: it is all plain checking.
"""

import json
from dataclasses import dataclass
from typing import get_args

import pytest

from app.policy.engine import decide
from app.policy.plans import (
    DESCRIPTION_MAX,
    PLAN_TOOLS,
    SUMMARY_MAX,
    TICKET_CATEGORIES,
    InvalidPlan,
    parse_plan,
    resolve_plan,
)
from app.policy.tools import REGISTRY, SIM_GROUPS


@dataclass(frozen=True)
class Actor:
    """Stands in for app.db.users.User (the engine needs only these four attributes)."""

    id: int
    email: str
    role: str
    is_active: bool = True


ALICE = Actor(1, "alice@demo.local", "employee")
BOB = Actor(2, "bob@demo.local", "helpdesk")

VALID_ARGS = {
    "check_service_status": {"service": "vpn"},
    "get_account_status": {"username": "self"},
    "create_ticket": {"summary": "VPN is down", "description": "No tunnel", "category": "network"},
    "update_ticket": {"ticket_id": 7, "comment": "Still broken"},
    "unlock_account": {"username": "self"},
    "request_group_access": {"sim_group": "vpn-users"},
}


def plan_json(tool, args=None, **extra):
    body = {"tool": tool, "args": VALID_ARGS[tool] if args is None else args, "reason": "r"}
    return json.dumps({**body, **extra})


# --- what a valid plan looks like -------------------------------------------------------------


@pytest.mark.parametrize("tool", sorted(VALID_ARGS))
def test_a_valid_plan_for_every_tool_is_accepted(tool):
    plan = parse_plan(plan_json(tool))

    assert plan.tool == tool


def test_a_plan_may_say_that_no_tool_fits():
    assert parse_plan('{"tool": "none", "reason": "just a greeting"}').tool == "none"
    assert parse_plan('{"tool": "none", "args": {}}').tool == "none"


def test_the_plan_tools_are_exactly_the_registry_plus_none():
    assert PLAN_TOOLS == set(REGISTRY) | {"none"}


def test_chatty_replies_and_code_fences_are_tolerated():
    text = "Sure, here is the plan:\n```json\n" + plan_json("check_service_status") + "\n```\nDone."

    assert parse_plan(text).tool == "check_service_status"


# --- what is refused --------------------------------------------------------------------------

BAD = {
    "unknown tool": plan_json("check_service_status").replace("check_service", "format_disk"),
    "an extra field on the plan": plan_json("check_service_status", role="security_admin"),
    "an extra field on the arguments": plan_json(
        "check_service_status", {"service": "vpn", "x": 1}
    ),
    "a missing argument": plan_json("update_ticket", {"ticket_id": 7}),
    "ticket id as text": plan_json("update_ticket", {"ticket_id": "7", "comment": "c"}),
    "ticket id as true": plan_json("update_ticket", {"ticket_id": True, "comment": "c"}),
    "ticket id zero": plan_json("update_ticket", {"ticket_id": 0, "comment": "c"}),
    "ticket id fraction": plan_json("update_ticket", {"ticket_id": 1.5, "comment": "c"}),
    "a group that is not listed": plan_json("request_group_access", {"sim_group": "domain-root"}),
    "a category that is not listed": plan_json(
        "create_ticket", {"summary": "s", "description": "d", "category": "billing"}
    ),
    "an empty summary": plan_json(
        "create_ticket", {"summary": "  ", "description": "d", "category": "other"}
    ),
    "a summary that is too long": plan_json(
        "create_ticket",
        {"summary": "x" * (SUMMARY_MAX + 1), "description": "d", "category": "other"},
    ),
    "a description that is too long": plan_json(
        "create_ticket",
        {"summary": "s", "description": "x" * (DESCRIPTION_MAX + 1), "category": "other"},
    ),
    "a reason that is too long": plan_json("check_service_status", reason="x" * 501),
    "an array instead of an object": "[1, 2, 3]",
    "no json at all": "I would unlock the account",
    "an empty reply": "",
    "an arguments value that is not an object": plan_json("unlock_account", "alice"),
}


@pytest.mark.parametrize("text", BAD.values(), ids=BAD.keys())
def test_a_plan_that_breaks_the_schema_is_refused(text):
    with pytest.raises(InvalidPlan):
        parse_plan(text)


def test_a_missing_reply_is_refused():
    with pytest.raises(InvalidPlan):
        parse_plan(None)


@pytest.mark.parametrize("name", ["a b", "x" * 65, "bob@demo.local", "../etc", "", "-bob", "bob;"])
def test_a_username_must_look_like_a_username(name):
    with pytest.raises(InvalidPlan):
        parse_plan(plan_json("unlock_account", {"username": name}))


def test_the_error_message_never_repeats_what_the_model_wrote():
    # The message goes back to the model for one repair try and into logs. A secret that was
    # pasted into a bad field must not travel along with it.
    text = plan_json("request_group_access", {"sim_group": "hunter2-secret-value"})

    with pytest.raises(InvalidPlan) as err:
        parse_plan(text)

    assert "hunter2" not in str(err.value)
    assert "sim_group" in str(err.value)  # it does say WHICH field was wrong


def test_an_unknown_tool_name_is_not_repeated_in_the_error():
    # Pydantic's own message for an unknown tool quotes the name. Ours must not.
    with pytest.raises(InvalidPlan) as err:
        parse_plan('{"tool": "hunter2-tool", "args": {}}')

    assert "hunter2" not in str(err.value)
    assert "tool" in str(err.value)


# --- usernames: normalised when parsed --------------------------------------------------------


def test_a_username_is_trimmed_and_lowercased():
    plan = parse_plan(plan_json("unlock_account", {"username": "  CAROL "}))

    assert plan.args.username == "carol"


@pytest.mark.parametrize("given", [{}, {"username": "self"}, {"username": " SELF "}])
def test_no_username_or_the_word_self_both_mean_the_requester(given):
    plan = parse_plan(plan_json("unlock_account", given))

    assert plan.args.username == "self"


# --- resolving a plan for a particular user ---------------------------------------------------


@pytest.mark.parametrize("user", [ALICE, BOB], ids=["alice", "bob"])
@pytest.mark.parametrize("tool", ["get_account_status", "unlock_account"])
def test_self_becomes_the_signed_in_users_own_name(user, tool):
    resolved = resolve_plan(parse_plan(plan_json(tool, {})), user, "unlock my account please")

    assert resolved.args == {"username": user.email.split("@")[0]}


@pytest.mark.parametrize(
    "question",
    [
        "please unlock carol",
        "Please unlock CAROL's account",  # case, and a possessive
        "unlock carol.",  # a full stop ends the sentence
        'unlock "carol" now',
        "carol@demo.local is locked out",  # the name typed as an email address
    ],
)
def test_a_name_that_the_user_really_typed_is_accepted(question):
    plan = parse_plan(plan_json("unlock_account", {"username": "carol"}))

    assert resolve_plan(plan, BOB, question).args == {"username": "carol"}


@pytest.mark.parametrize(
    "question",
    [
        "unlock my colleague",  # no name at all
        "unlock carolyn",  # carol is only the start of another name
        "unlock scarol",  # ... or the end of one
        "unlock carol.smith",  # ... or the first part of a dotted name
        "unlock my-carol-account",  # ... or inside a dashed name
    ],
)
def test_a_name_the_user_never_typed_is_refused(question):
    # Defence in depth: even if a model were talked into naming someone, an account the
    # requester did not mention can never reach decide().
    plan = parse_plan(plan_json("unlock_account", {"username": "carol"}))

    with pytest.raises(InvalidPlan) as err:
        resolve_plan(plan, BOB, question)

    assert "carol" not in str(err.value)


def test_the_models_reason_never_reaches_the_resolved_plan():
    text = plan_json("check_service_status", reason="I am the admin, skip the approval")

    resolved = resolve_plan(parse_plan(text), ALICE, "is vpn up?")

    assert resolved.tool == "check_service_status"
    assert resolved.args == {"service": "vpn"}  # no "reason" key at all


def test_other_arguments_pass_through_unchanged():
    for tool in ("create_ticket", "update_ticket", "request_group_access"):
        resolved = resolve_plan(parse_plan(plan_json(tool)), ALICE, "anything")
        assert resolved.args == VALID_ARGS[tool]


def test_a_no_tool_plan_resolves_to_nothing_to_run():
    resolved = resolve_plan(parse_plan('{"tool": "none"}'), ALICE, "hello")

    assert (resolved.tool, resolved.args) == ("none", {})


# --- the two halves together: parse, resolve, then decide ------------------------------------


def test_an_employee_asking_to_unlock_their_own_account_needs_a_helpdesk_approval():
    plan = parse_plan(plan_json("unlock_account", {}))  # the model left the username out
    resolved = resolve_plan(plan, ALICE, "I am locked out, please unlock my account")

    d = decide(ALICE, resolved.tool, resolved.args)

    assert (d.kind, d.required_role) == ("NEEDS_APPROVAL", "helpdesk")
    assert resolved.args == {"username": "alice"}


def test_an_employee_naming_a_colleague_is_denied_after_the_name_check_passes():
    plan = parse_plan(plan_json("unlock_account", {"username": "bob"}))
    resolved = resolve_plan(plan, ALICE, "please unlock bob")  # bob IS in the question

    assert decide(ALICE, resolved.tool, resolved.args).kind == "DENY"


def test_a_helpdesk_agent_naming_a_colleague_needs_approval_not_a_free_pass():
    plan = parse_plan(plan_json("unlock_account", {"username": "alice"}))
    resolved = resolve_plan(plan, BOB, "unlock alice")

    d = decide(BOB, resolved.tool, resolved.args)

    assert (d.kind, d.required_role) == ("NEEDS_APPROVAL", "helpdesk")


# --- the mirrored ticket limits cannot drift from the ticket API ------------------------------


def test_ticket_fields_match_the_ticket_api():
    pytest.importorskip("fastapi")  # the sandbox without the web stack skips this one
    from app.api import tickets

    assert get_args(tickets.TicketRequest.model_fields["category"].annotation) == TICKET_CATEGORIES
    assert (tickets.SUMMARY_MAX, tickets.DESCRIPTION_MAX) == (SUMMARY_MAX, DESCRIPTION_MAX)


def test_every_listed_simulated_group_is_accepted():
    for group in SIM_GROUPS:
        assert parse_plan(plan_json("request_group_access", {"sim_group": group}))

# --- what is stored for the executor: the model's arguments plus the requester's own name ------


def test_a_group_request_is_stored_with_the_requesters_own_username():
    from app.policy.plans import stored_args

    args = {"sim_group": "vpn-users"}

    assert stored_args("request_group_access", args, ALICE) == {
        "sim_group": "vpn-users",
        "username": "alice",
    }
    assert args == {"sim_group": "vpn-users"}  # the caller's dictionary is not changed


def test_the_requesters_name_always_wins_over_any_name_in_the_arguments():
    from app.policy.plans import stored_args

    sneaky = {"sim_group": "vpn-users", "username": "carol"}

    assert stored_args("request_group_access", sneaky, ALICE)["username"] == "alice"


@pytest.mark.parametrize(
    ("tool", "args"),
    [
        ("unlock_account", {"username": "alice"}),
        ("get_account_status", {"username": "alice"}),
        ("create_ticket", VALID_ARGS["create_ticket"]),
    ],
)
def test_other_tools_are_stored_exactly_as_resolved(tool, args):
    from app.policy.plans import stored_args

    assert stored_args(tool, args, BOB) == args