"""The SIMULATED corporate directory that tools act on (BRIEF sections 7 and 8).

Everything here reads and writes only the three sim_ tables. It must never touch users, groups,
user_groups, document_acl, documents or chunks, so nothing a tool does can change what anyone
may read in Tier0. tests/unit/test_policy_boundary.py enforces this for the whole package.

Demo data only. Nothing here is a real directory, Okta or ServiceNow.
"""

from typing import Any

from sqlalchemy import Connection, Engine, text

# The usernames are the part before the @ of the demo users' emails (a test keeps the two lists
# equal). alice starts locked, so the demo can show an unlock request being approved.
SIM_ACCOUNTS = (
    ("alice", True),
    ("bob", False),
    ("carol", False),
    ("dave", False),
    ("erin", False),
)
SIM_SERVICES = (
    ("vpn", "operational", None),
    ("wifi", "operational", None),
    ("email", "degraded", "Delayed delivery (simulated incident)"),
    ("file-share", "operational", None),
    ("printing", "outage", "Print queue is down (simulated incident)"),
)

INSERT_ACCOUNT = text(
    """
    INSERT INTO sim_accounts (username, locked) VALUES (:username, :locked)
    ON CONFLICT (username) DO NOTHING
    """
)
INSERT_SERVICE = text(
    """
    INSERT INTO sim_services (name, status, note) VALUES (:name, :status, :note)
    ON CONFLICT (name) DO NOTHING
    """
)


SELECT_SERVICE = text("SELECT status, note FROM sim_services WHERE name = :name")
SELECT_ACCOUNT = text("SELECT locked FROM sim_accounts WHERE username = :username")
SELECT_MEMBERSHIPS = text(
    "SELECT sim_group FROM sim_group_memberships WHERE username = :username ORDER BY sim_group"
)


def service_status(conn: Connection, name: str) -> dict[str, Any]:
    """Read one simulated service. An unknown name is an answer (found False), not an error."""
    row = conn.execute(SELECT_SERVICE, {"name": name}).first()
    if row is None:
        return {"service": name, "found": False}
    return {"service": name, "found": True, "status": row.status, "note": row.note}


def account_status(conn: Connection, username: str) -> dict[str, Any]:
    """Read one simulated account and its simulated groups. Reads only: changes nothing."""
    row = conn.execute(SELECT_ACCOUNT, {"username": username}).first()
    if row is None:
        return {"username": username, "found": False}
    groups = conn.execute(SELECT_MEMBERSHIPS, {"username": username}).scalars().all()
    return {"username": username, "found": True, "locked": row.locked, "groups": list(groups)}


LOCK_ACCOUNT_ROW = text("SELECT locked FROM sim_accounts WHERE username = :username FOR UPDATE")
UNLOCK_ACCOUNT = text(
    "UPDATE sim_accounts SET locked = false, updated_at = now() WHERE username = :username"
)
ADD_MEMBERSHIP = text(
    """
    INSERT INTO sim_group_memberships (username, sim_group) VALUES (:username, :sim_group)
    ON CONFLICT (username, sim_group) DO NOTHING
    RETURNING username
    """
)


def unlock_account(conn: Connection, username: str) -> dict[str, Any]:
    """Unlock a simulated account. Changes only sim_accounts.

    An account that does not exist is an error (the tool fails and is recorded as failed), not
    a quiet success: an approver approved something that could not happen.
    """
    row = conn.execute(LOCK_ACCOUNT_ROW, {"username": username}).first()
    if row is None:
        raise LookupError("no such simulated account")
    conn.execute(UNLOCK_ACCOUNT, {"username": username})
    return {"username": username, "was_locked": row.locked, "unlocked": True}


def grant_group(conn: Connection, username: str, sim_group: str) -> dict[str, Any]:
    """Add a simulated group membership. Changes only sim_group_memberships.

    Already a member is fine (granted is False). An unknown account makes the foreign key fail,
    so the tool fails and is recorded as failed.
    """
    added = conn.execute(ADD_MEMBERSHIP, {"username": username, "sim_group": sim_group}).first()
    return {"username": username, "sim_group": sim_group, "granted": added is not None}


def seed_sim(engine: Engine) -> tuple[int, int]:
    """Add the demo accounts and services that are missing. Safe to run again: an existing row
    is never modified, so re-seeding does not re-lock an account that was unlocked.

    Returns (accounts created, services created).
    """
    with engine.begin() as conn:
        accounts = sum(
            conn.execute(INSERT_ACCOUNT, {"username": name, "locked": locked}).rowcount
            for name, locked in SIM_ACCOUNTS
        )
        services = sum(
            conn.execute(INSERT_SERVICE, {"name": name, "status": status, "note": note}).rowcount
            for name, status, note in SIM_SERVICES
        )
    return accounts, services