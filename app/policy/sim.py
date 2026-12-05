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