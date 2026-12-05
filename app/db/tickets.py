"""Creating tickets: idempotent, and audited in the same transaction (BRIEF section 8, T1)."""

from dataclasses import dataclass

from sqlalchemy import Connection, Engine, text

from app.db.audit import record_audit
from app.db.runs import IdempotencyConflict


@dataclass(frozen=True)
class Ticket:
    id: int
    created_by: int
    summary: str
    description: str
    category: str
    status: str
    source_run_id: int | None


# DO NOTHING, not DO UPDATE: a retry must never change the original ticket.
_INSERT = text(
    """
    INSERT INTO tickets (created_by, summary, description, category, source_run_id,
                         idempotency_key)
    VALUES (:created_by, :summary, :description, :category, :source_run_id, :key)
    ON CONFLICT (created_by, idempotency_key) DO NOTHING
    RETURNING id
    """
)
_SELECT = text(
    """
    SELECT id, created_by, summary, description, category, status, source_run_id
    FROM tickets
    WHERE created_by = :created_by AND idempotency_key = :key
    """
)


def create_ticket_in(
    conn: Connection,
    *,
    created_by: int,
    summary: str,
    description: str,
    category: str,
    source_run_id: int | None,
    idempotency_key: str,
    request_id: str | None = None,
) -> tuple[Ticket, bool]:
    """Create a ticket and its audit row on a connection the CALLER owns, so the caller can add
    more work to the same transaction (the tool executor also sets the invocation SUCCEEDED).

    Return (ticket, created). created is False when this key was already used.
    Raises IdempotencyConflict when the key exists for this user with different content.
    """
    params = {
        "created_by": created_by,
        "summary": summary,
        "description": description,
        "category": category,
        "source_run_id": source_run_id,
        "key": idempotency_key,
    }
    inserted = conn.execute(_INSERT, params).first()
    if inserted is not None:
        # Same transaction as the INSERT: a ticket without an audit row cannot exist.
        record_audit(
            conn,
            actor_id=created_by,
            event_type="ticket_created",
            object_type="ticket",
            object_id=inserted.id,
            detail={"category": category, "source_run_id": source_run_id},
            request_id=request_id,
        )
    # If another transaction is inserting the same key right now, the INSERT above waited
    # for it to commit, so this SELECT already sees the committed row.
    row = conn.execute(_SELECT, params).one()

    same_content = (row.summary, row.description, row.category, row.source_run_id) == (
        summary,
        description,
        category,
        source_run_id,
    )
    if not same_content:
        raise IdempotencyConflict(idempotency_key)
    return Ticket(*row), inserted is not None


def create_ticket(
    engine: Engine,
    *,
    created_by: int,
    summary: str,
    description: str,
    category: str,
    source_run_id: int | None,
    idempotency_key: str,
    request_id: str | None = None,
) -> tuple[Ticket, bool]:
    """Create a ticket in a transaction of its own (what POST /tickets does)."""
    with engine.begin() as conn:
        return create_ticket_in(
            conn,
            created_by=created_by,
            summary=summary,
            description=description,
            category=category,
            source_run_id=source_run_id,
            idempotency_key=idempotency_key,
            request_id=request_id,
        )