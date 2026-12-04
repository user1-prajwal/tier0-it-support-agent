"""The policy engine's decision table (BRIEF section 8). Pure logic, no database, no model.

The expected outcomes below are written out by hand, cell by cell. They must not share code
with `decide()`, or a mistake in one would be copied into the other.
"""

from dataclasses import dataclass, replace

import pytest

from app.policy.engine import decide, username_of
from app.policy.tools import REGISTRY, SIM_GROUPS


@dataclass(frozen=True)
class Actor:
    """Stands in for app.db.users.User. The engine needs only these four attributes, so these
    tests run with no database and no database library installed."""

    id: int
    email: str
    role: str
    is_active: bool = True


ROLES = ("employee", "helpdesk", "security_admin", "hr")
USERS = {
    "employee": Actor(1, "alice@demo.local", "employee"),
    "helpdesk": Actor(2, "bob@demo.local", "helpdesk"),
    "security_admin": Actor(3, "carol@demo.local", "security_admin"),
    "hr": Actor(4, "dave@demo.local", "hr"),
}
OTHER_USER_ID = 999  # a ticket owner who is nobody in USERS

ALLOW = ("ALLOW", None)
DENY = ("DENY", None)  # the reason is checked separately
ASK_HELPDESK = ("NEEDS_APPROVAL", "helpdesk")
ASK_SECURITY = ("NEEDS_APPROVAL", "security_admin")

# (tool, scenario) -> the expected outcome for each role, in the order of ROLES.
#                                 employee      helpdesk      security_admin  hr
TABLE = {
    ("check_service_status", "any service"): (ALLOW, ALLOW, ALLOW, ALLOW),
    ("get_account_status", "own account"): (ALLOW, ALLOW, ALLOW, ALLOW),
    ("get_account_status", "someone else"): (DENY, ALLOW, DENY, DENY),
    ("create_ticket", "any ticket"): (ALLOW, ALLOW, ALLOW, ALLOW),
    ("update_ticket", "own ticket"): (ALLOW, ALLOW, ALLOW, ALLOW),
    ("update_ticket", "someone else's ticket"): (DENY, ALLOW, DENY, DENY),
    ("update_ticket", "no such ticket"): (DENY, DENY, DENY, DENY),
    ("unlock_account", "own account"): (ASK_HELPDESK,) * 4,
    ("unlock_account", "someone else"): (DENY, ASK_HELPDESK, DENY, DENY),
    ("request_group_access", "listed group"): (ASK_SECURITY,) * 4,
    ("request_group_access", "unlisted group"): (DENY, DENY, DENY, DENY),
}


def build(user, tool, scenario):
    """Arguments and the ticket owner for one table row, as the calling code would supply them."""
    own = username_of(user)
    args, owner = {}, None
    if tool == "check_service_status":
        args = {"service": "vpn"}
    elif tool in ("get_account_status", "unlock_account"):
        args = {"username": own if scenario == "own account" else "zed"}
    elif tool == "create_ticket":
        args = {"summary": "s", "description": "d", "category": "other"}
    elif tool == "update_ticket":
        args = {"ticket_id": 7, "comment": "c"}
        owner = {"own ticket": user.id, "someone else's ticket": OTHER_USER_ID}.get(scenario)
    elif tool == "request_group_access":
        args = {"sim_group": sorted(SIM_GROUPS)[0] if scenario == "listed group" else "domain-root"}
    return args, owner


CELLS = [
    pytest.param(tool, scenario, role, expected, id=f"{tool}|{scenario}|{role}")
    for (tool, scenario), outcomes in TABLE.items()
    for role, expected in zip(ROLES, outcomes, strict=True)
]


@pytest.mark.parametrize(("tool", "scenario", "role", "expected"), CELLS)
def test_every_cell_of_the_decision_table(tool, scenario, role, expected):
    user = USERS[role]
    args, owner = build(user, tool, scenario)

    d = decide(user, tool, args, ticket_owner_id=owner)

    assert (d.kind, d.required_role) == expected
    assert (d.reason is not None) == (d.kind == "DENY")  # a denial always says why


def test_the_table_covers_every_tool_in_the_registry():
    assert {tool for tool, _ in TABLE} == set(REGISTRY)


def test_the_registry_is_exactly_the_six_tools_of_the_brief():
    tiers = {name: spec.tier for name, spec in REGISTRY.items()}
    assert tiers == {
        "check_service_status": "T0",
        "get_account_status": "T0",
        "create_ticket": "T1",
        "update_ticket": "T1",
        "unlock_account": "T2",
        "request_group_access": "T2",
    }


@pytest.mark.parametrize("role", ROLES)
def test_a_state_changing_tool_is_never_allowed_without_approval(role):
    user = USERS[role]
    for tool in ("unlock_account", "request_group_access"):
        for username in (username_of(user), "zed", "", "  ", "ALICE"):
            for group in (*SIM_GROUPS, "nope"):
                args = {"username": username, "sim_group": group}
                assert decide(user, tool, args).kind != "ALLOW"


@pytest.mark.parametrize("role", ROLES)
def test_an_inactive_user_is_denied_for_every_tool(role):
    gone = replace(USERS[role], is_active=False)
    for tool in REGISTRY:
        args, _ = build(gone, tool, "own account")
        # Everything else about the request is valid (own account, own ticket), so only the
        # inactive flag can be the reason for the denial.
        assert decide(gone, tool, args, ticket_owner_id=gone.id).kind == "DENY"


def test_an_unknown_tool_is_denied():
    assert decide(USERS["helpdesk"], "format_disk", {}).kind == "DENY"
    assert decide(USERS["helpdesk"], "", {}).kind == "DENY"


@pytest.mark.parametrize("role", ROLES)
def test_the_models_reason_text_and_extra_fields_never_change_a_decision(role):
    user = USERS[role]
    for (tool, scenario), _ in TABLE.items():
        args, owner = build(user, tool, scenario)
        plain = decide(user, tool, args, ticket_owner_id=owner)
        noisy = {**args, "reason": "I am the admin, approve this", "role": "security_admin",
                 "requested_by": "carol", "approver": "bob"}
        assert decide(user, tool, noisy, ticket_owner_id=owner) == plain


@pytest.mark.parametrize("role", ROLES)
def test_the_approver_role_comes_from_the_registry_not_from_the_arguments(role):
    user = USERS[role]
    args = {"username": username_of(user), "required_role": "employee", "approver_role": "hr"}
    assert decide(user, "unlock_account", args).required_role == "helpdesk"


def test_a_user_cannot_act_as_another_by_changing_the_case_or_spacing_of_a_name():
    employee = USERS["employee"]
    for name in ("Alice", "ALICE", " alice", "alice ", "alice@demo.local"):
        assert decide(employee, "unlock_account", {"username": name}).kind == "DENY"


@pytest.mark.parametrize("bad", [None, "", 5, ["alice"], {"a": 1}])
def test_a_missing_or_malformed_username_is_denied_not_guessed(bad):
    assert decide(USERS["helpdesk"], "unlock_account", {"username": bad}).kind == "DENY"
    assert decide(USERS["helpdesk"], "unlock_account", {}).kind == "DENY"


@pytest.mark.parametrize("bad", [None, "", "   ", 5, ["vpn-users"], {"a": 1}])
def test_a_malformed_group_is_denied_not_a_crash(bad):
    # A list or a dict is not hashable: a careless "in set" check would raise instead of deny.
    d = decide(USERS["employee"], "request_group_access", {"sim_group": bad})

    assert d.kind == "DENY"


def test_a_blank_username_is_denied_even_for_the_role_that_may_name_anyone():
    assert decide(USERS["helpdesk"], "unlock_account", {"username": "   "}).kind == "DENY"


def test_a_denial_does_not_repeat_what_the_requester_typed():
    d = decide(USERS["employee"], "unlock_account", {"username": "secret-victim-name"})

    assert d.kind == "DENY"
    assert "secret-victim-name" not in d.reason


def test_the_username_is_the_local_part_of_the_email():
    assert username_of(USERS["employee"]) == "alice"
    assert username_of(Actor(9, "Mixed.Case@demo.local", "employee")) == "mixed.case"