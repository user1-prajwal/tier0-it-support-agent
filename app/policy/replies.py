"""What the user is told about an action (BRIEF section 8). Pure functions, no database.

Every action reply has the keys of a knowledge reply (status, message, citations, ticket_offer)
plus `action`: null, or {"tool", "result"} for a finished action. Both flows therefore return one
shape the client can handle the same way.

Messages are fixed wording filled with values that code or the simulated directory produced. A
refusal is one fixed sentence chosen by the reason code from decide(), never anything the model
or the user wrote.
"""

from collections.abc import Callable
from typing import Any

from app.policy.engine import (
    ACCOUNT_INACTIVE,
    INVALID_ARGUMENTS,
    NOT_ALLOWED,
    OWN_ACCOUNT_ONLY,
    UNKNOWN_GROUP,
    UNKNOWN_TOOL,
)

PENDING_MESSAGE = (
    "This needs approval from another person before anything changes. "
    "Your request is waiting for them."
)
REPHRASE_MESSAGE = (
    "I couldn't turn that into an action I can carry out safely. Please rephrase it and name "
    "the account, ticket number or service you mean."
)
UNAVAILABLE_MESSAGE = (
    "I can't work out this request right now. Nothing was changed. Please try again shortly."
)
FAILED_MESSAGE = "That action failed. Nothing was changed."
REJECTED_MESSAGE = "A person rejected this request. Nothing was changed."
EXPIRED_MESSAGE = "Nobody decided this request in time, so it expired. Nothing was changed."
UNCERTAIN_MESSAGE = (
    "I could not confirm whether this action finished. It will not be repeated. "
    "Please ask the helpdesk to check."
)
DENIED_FALLBACK = "You are not allowed to do that."

# decide() answers with a short code. The user gets one fixed sentence per code. A test fails if
# a code of the engine has no sentence here.
DENIED_MESSAGES = {
    ACCOUNT_INACTIVE: "Your account is not active, so I can't act for you.",
    UNKNOWN_TOOL: DENIED_FALLBACK,
    INVALID_ARGUMENTS: "I couldn't tell which account you mean. Please name it.",
    OWN_ACCOUNT_ONLY: "You can only do that for your own account.",
    NOT_ALLOWED: "You are not allowed to do that, or that ticket does not exist.",
    UNKNOWN_GROUP: "That is not a group you can ask for.",
}


def _reply(status: str, message: str, action: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "status": status,
        "message": message,
        "citations": [],
        "ticket_offer": False,
        "action": action,
    }


def pending_reply() -> dict[str, Any]:
    return _reply("pending_approval", PENDING_MESSAGE)


def rephrase_reply() -> dict[str, Any]:
    return _reply("rephrase", REPHRASE_MESSAGE)


def unavailable_reply() -> dict[str, Any]:
    return _reply("unavailable", UNAVAILABLE_MESSAGE)


def rejected_reply() -> dict[str, Any]:
    return _reply("rejected", REJECTED_MESSAGE)


def expired_reply() -> dict[str, Any]:
    return _reply("expired", EXPIRED_MESSAGE)


def uncertain_reply() -> dict[str, Any]:
    return _reply("uncertain", UNCERTAIN_MESSAGE)


def denied_reply(reason: str | None) -> dict[str, Any]:
    return _reply("denied", DENIED_MESSAGES.get(reason or "", DENIED_FALLBACK))


def failed_reply(tool: str) -> dict[str, Any]:
    return _reply("failed", FAILED_MESSAGE, {"tool": tool, "result": None})


# --- one sentence per tool, built from the tool's own result ----------------------------------


def _service(result: dict) -> str:
    name = result.get("service", "that service")
    if not result.get("found"):
        return f"I don't have a service called {name}."
    note = f" {result['note']}" if result.get("note") else ""
    return f"{name} is {result.get('status', 'in an unknown state')}.{note}"


def _account(result: dict) -> str:
    name = result.get("username", "that account")
    if not result.get("found"):
        return f"There is no account called {name}."
    state = "locked" if result.get("locked") else "active"
    groups = result.get("groups") or []
    suffix = f" Groups: {', '.join(groups)}." if groups else ""
    return f"Account {name} is {state}.{suffix}"


def _created(result: dict) -> str:
    number = result.get("ticket_id", "?")
    if result.get("created", True):
        return f"Ticket #{number} created."
    return f"Ticket #{number} already exists for this request."


def _commented(result: dict) -> str:
    return f"Added your comment to ticket #{result.get('ticket_id', '?')}."


def _unlocked(result: dict) -> str:
    name = result.get("username", "The account")
    if result.get("was_locked", True):
        return f"Account {name} is unlocked."
    return f"Account {name} was not locked."


def _group(result: dict) -> str:
    name, group = result.get("username", "The account"), result.get("sim_group", "the group")
    if result.get("granted", True):
        return f"{name} now has access to {group}."
    return f"{name} already had access to {group}."


# A test fails if this table and the tool registry ever differ.
DONE_MESSAGES: dict[str, Callable[[dict], str]] = {
    "check_service_status": _service,
    "get_account_status": _account,
    "create_ticket": _created,
    "update_ticket": _commented,
    "unlock_account": _unlocked,
    "request_group_access": _group,
}


def done_reply(tool: str, result: dict[str, Any]) -> dict[str, Any]:
    describe = DONE_MESSAGES.get(tool)
    message = describe(result) if describe else "Done."
    return _reply("done", message, {"tool": tool, "result": result})