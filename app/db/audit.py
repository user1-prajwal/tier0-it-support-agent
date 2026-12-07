"""Writing audit events. Append-only: a database trigger refuses UPDATE and DELETE.

record_audit takes an open connection, not an engine, on purpose: the caller writes the audit
row inside the SAME transaction as the change it describes, so neither can exist without the
other. Details hold ids and categories, never free text typed by a user.
"""

import json
from typing import Any

from sqlalchemy import Connection, text

from app.observability.context import current_request_id

_INSERT = text(
    """
    INSERT INTO audit_events (actor_id, event_type, object_type, object_id, detail, request_id)
    VALUES (:actor_id, :event_type, :object_type, :object_id, CAST(:detail AS jsonb),
            :request_id)
    """
)


def record_audit(
    conn: Connection,
    *,
    actor_id: int | None,
    event_type: str,
    object_type: str,
    object_id: int | str,
    detail: dict[str, Any] | None = None,
    request_id: str | None = None,
) -> None:
    if request_id is None:  # the request being handled, if any (a sweep has none)
        request_id = current_request_id()
    conn.execute(
        _INSERT,
        {
            "actor_id": actor_id,  # None means the system acted (for example an expiry)
            "event_type": event_type,
            "object_type": object_type,
            "object_id": str(object_id),
            "detail": json.dumps(detail or {}),
            "request_id": request_id,
        },
    )