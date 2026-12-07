"""Small HTTP pieces shared by the endpoints."""

from typing import Any

from app.policy.replies import pending_reply

# Starlette renamed status.HTTP_422_UNPROCESSABLE_ENTITY to ..._CONTENT (RFC 9110) and the old
# name now warns. pyproject allows fastapi>=0.115, where only the old name exists, so the plain
# number works on every allowed version.
UNPROCESSABLE = 422


def stored_reply(status: str, result: dict[str, Any] | None) -> dict[str, Any] | None:
    """The reply a client sees for a stored run. Used by POST /chat and GET /runs/{id}, so the
    same run reads the same everywhere.

    A run that waits for a person has no stored result yet. Its wording depends on nothing
    stored, so the first request and every later read show the same text. A run still RUNNING
    has no reply at all."""
    if status == "AWAITING_APPROVAL" and result is None:
        return pending_reply()
    return result