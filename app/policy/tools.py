"""The tool registry (BRIEF section 8): which tools exist and what each one needs.

This is data only. The model never chooses a tier, an approver or who may act on whose behalf.
Every tool acts on SIMULATED systems.
"""

from dataclasses import dataclass

T0 = "T0"  # read-only: runs at once
T1 = "T1"  # low-risk write: runs at once, always audited and idempotent
T2 = "T2"  # state-changing: runs only after a human approval from a different person

# The only simulated groups a user may ask for. These are plain text values, not foreign keys
# into the real `groups` table: asking for one never changes what anyone can read in Tier0.
SIM_GROUPS = frozenset({"vpn-users", "build-readonly", "shared-mailbox-sales"})

NO_ROLES: frozenset[str] = frozenset()


@dataclass(frozen=True)
class ToolSpec:
    name: str
    tier: str
    # Which arguments the tool takes that need a permission check.
    username_arg: bool = False  # acts on an account named by "username"
    ticket_arg: bool = False  # acts on an existing ticket
    group_arg: bool = False  # asks for a simulated group named by "sim_group"
    # Roles that may act on someone else's account or ticket. Everyone else: their own only.
    staff_roles: frozenset[str] = NO_ROLES
    # The role that must approve a T2 tool. Never the requester (checked when deciding).
    approver_role: str | None = None


HELPDESK = frozenset({"helpdesk"})

REGISTRY: dict[str, ToolSpec] = {
    spec.name: spec
    for spec in (
        ToolSpec("check_service_status", T0),
        ToolSpec("get_account_status", T0, username_arg=True, staff_roles=HELPDESK),
        ToolSpec("create_ticket", T1),
        ToolSpec("update_ticket", T1, ticket_arg=True, staff_roles=HELPDESK),
        ToolSpec(
            "unlock_account",
            T2,
            username_arg=True,
            staff_roles=HELPDESK,
            approver_role="helpdesk",
        ),
        ToolSpec("request_group_access", T2, group_arg=True, approver_role="security_admin"),
    )
}