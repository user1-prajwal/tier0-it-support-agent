"""decide(): the one place that says who may run which tool (BRIEF section 8).

A pure function. Its inputs are the authenticated user, the tool registry and the validated
arguments. It never sees the prompt, the retrieved text or the model's stated reason, so nothing
the model writes can change a decision. For the same inputs it always returns the same answer.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from app.policy.tools import REGISTRY, SIM_GROUPS, T2

# Fixed reason strings. They never repeat what the requester typed, so a denial cannot be used
# to learn whether an account, a ticket or a group exists.
ACCOUNT_INACTIVE = "account_inactive"
UNKNOWN_TOOL = "unknown_tool"
INVALID_ARGUMENTS = "invalid_arguments"
OWN_ACCOUNT_ONLY = "own_account_only"
NOT_ALLOWED = "not_allowed"
UNKNOWN_GROUP = "unknown_group"


class Actor(Protocol):
    """What decide() needs to know about the requester. app.db.users.User fits this."""

    @property
    def id(self) -> int: ...
    @property
    def email(self) -> str: ...
    @property
    def role(self) -> str: ...
    @property
    def is_active(self) -> bool: ...


@dataclass(frozen=True)
class Decision:
    kind: Literal["ALLOW", "NEEDS_APPROVAL", "DENY"]
    required_role: str | None = None  # set only for NEEDS_APPROVAL
    reason: str | None = None  # set only for DENY


def username_of(user: Actor) -> str:
    """The simulated-directory name of a user: the part of the email before the @."""
    return user.email.split("@", 1)[0].lower()


def _deny(reason: str) -> Decision:
    return Decision("DENY", reason=reason)


def decide(
    user: Actor,
    tool: str,
    args: Mapping[str, Any],
    *,
    ticket_owner_id: int | None = None,
) -> Decision:
    """ALLOW, NEEDS_APPROVAL(role) or DENY(reason).

    `ticket_owner_id` is looked up by the calling code from the database for the ticket the plan
    names. It is a fact about the world, never something the model supplies. A ticket that does
    not exist is None and is refused with the same reason as a ticket the user may not touch.
    """
    if not user.is_active:
        return _deny(ACCOUNT_INACTIVE)

    spec = REGISTRY.get(tool)
    if spec is None:
        return _deny(UNKNOWN_TOOL)

    if spec.username_arg:
        username = args.get("username")
        if not isinstance(username, str) or not username.strip():
            return _deny(INVALID_ARGUMENTS)
        # Exact comparison, no case folding: the plan step lowercases and checks the name
        # first, so this function and the executor can never disagree about whose account it is.
        # A mismatch is refused, never silently rewritten to the requester's own name.
        if username != username_of(user) and user.role not in spec.staff_roles:
            return _deny(OWN_ACCOUNT_ONLY)

    if spec.ticket_arg and (
        ticket_owner_id is None
        or (ticket_owner_id != user.id and user.role not in spec.staff_roles)
    ):
        return _deny(NOT_ALLOWED)

    if spec.group_arg:
        group = args.get("sim_group")
        # isinstance first: a list or dict is unhashable and would crash the set lookup.
        if not isinstance(group, str) or group not in SIM_GROUPS:
            return _deny(UNKNOWN_GROUP)

    if spec.tier == T2:
        return Decision("NEEDS_APPROVAL", required_role=spec.approver_role)
    return Decision("ALLOW")