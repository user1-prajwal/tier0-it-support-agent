"""The reply shape for action runs. Pure functions, so these tests need no database.

Every message is built from fixed wording plus values that code or the simulated directory
produced. Nothing here repeats what the model or the user wrote, apart from names that already
passed the plan checks.
"""

import pytest

from app.policy import engine, replies
from app.policy.engine import NOT_ALLOWED, OWN_ACCOUNT_ONLY
from app.policy.tools import REGISTRY

KEYS = {"status", "message", "citations", "ticket_offer", "action"}


def test_every_reply_has_the_same_keys_as_the_knowledge_reply_plus_action():
    built = [
        replies.pending_reply(),
        replies.rephrase_reply(),
        replies.unavailable_reply(),
        replies.denied_reply(NOT_ALLOWED),
        replies.failed_reply("create_ticket"),
        replies.rejected_reply(),
        replies.expired_reply(),
        replies.uncertain_reply(),
        replies.done_reply("create_ticket", {"ticket_id": 3, "created": True}),
    ]
    for reply in built:
        assert set(reply) == KEYS
        assert reply["citations"] == [] and reply["ticket_offer"] is False


def test_a_denial_is_one_fixed_sentence_chosen_by_the_reason_code():
    reply = replies.denied_reply(OWN_ACCOUNT_ONLY)

    assert reply["status"] == "denied"
    assert reply["message"] == "You can only do that for your own account."
    assert reply["action"] is None
    assert OWN_ACCOUNT_ONLY not in reply["message"]  # the internal code is not shown


def test_an_unknown_or_missing_reason_gets_the_generic_sentence():
    assert replies.denied_reply("anything-else")["message"] == replies.DENIED_FALLBACK
    assert replies.denied_reply(None)["message"] == replies.DENIED_FALLBACK


def test_every_reason_code_of_the_engine_has_its_own_sentence():
    # The engine's reason codes are its upper-case string constants with a snake_case value.
    codes = {
        value
        for name, value in vars(engine).items()
        if name.isupper() and isinstance(value, str) and value.islower()
    }
    assert codes == set(replies.DENIED_MESSAGES)


def test_pending_does_not_claim_the_action_happened():
    reply = replies.pending_reply()

    assert reply["status"] == "pending_approval"
    assert "approval" in reply["message"].lower()
    assert reply["action"] is None


@pytest.mark.parametrize(
    ("tool", "result", "expected"),
    [
        (
            "check_service_status",
            {"service": "email", "found": True, "status": "degraded", "note": "Delayed delivery"},
            "email is degraded. Delayed delivery",
        ),
        (
            "check_service_status",
            {"service": "vpn", "found": True, "status": "operational", "note": None},
            "vpn is operational.",
        ),
        (
            "check_service_status",
            {"service": "toaster", "found": False},
            "I don't have a service called toaster.",
        ),
        (
            "get_account_status",
            {"username": "alice", "found": True, "locked": True, "groups": ["vpn-users"]},
            "Account alice is locked. Groups: vpn-users.",
        ),
        (
            "get_account_status",
            {"username": "bob", "found": True, "locked": False, "groups": []},
            "Account bob is active.",
        ),
        (
            "get_account_status",
            {"username": "zed", "found": False},
            "There is no account called zed.",
        ),
        ("create_ticket", {"ticket_id": 7, "created": True}, "Ticket #7 created."),
        (
            "create_ticket",
            {"ticket_id": 7, "created": False},
            "Ticket #7 already exists for this request.",
        ),
        (
            "update_ticket",
            {"ticket_id": 7, "comment_id": 2},
            "Added your comment to ticket #7.",
        ),
        (
            "unlock_account",
            {"username": "alice", "was_locked": True, "unlocked": True},
            "Account alice is unlocked.",
        ),
        (
            "unlock_account",
            {"username": "alice", "was_locked": False, "unlocked": True},
            "Account alice was not locked.",
        ),
        (
            "request_group_access",
            {"username": "alice", "sim_group": "vpn-users", "granted": True},
            "alice now has access to vpn-users.",
        ),
        (
            "request_group_access",
            {"username": "alice", "sim_group": "vpn-users", "granted": False},
            "alice already had access to vpn-users.",
        ),
    ],
)
def test_a_finished_action_is_reported_from_its_result(tool, result, expected):
    reply = replies.done_reply(tool, result)

    assert reply["status"] == "done"
    assert reply["message"] == expected
    assert reply["action"] == {"tool": tool, "result": result}


def test_every_registry_tool_has_a_message_so_a_new_tool_cannot_be_forgotten():
    assert set(replies.DONE_MESSAGES) == set(REGISTRY)


@pytest.mark.parametrize("tool", sorted(REGISTRY))
def test_a_result_that_is_missing_fields_still_gives_a_reply(tool):
    # The result comes back from the database as JSON. A reply must never raise on its shape.
    reply = replies.done_reply(tool, {})

    assert reply["status"] == "done"
    assert isinstance(reply["message"], str) and reply["message"]