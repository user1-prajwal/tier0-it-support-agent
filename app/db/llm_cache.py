"""The llm_cache table: store, look up and delete cached replies. Plain SQL.

Expiry is decided by the database clock (now()), in the lookup itself, so an expired row is
never served even before the sweep deletes it.
"""

import json
from typing import Any

from sqlalchemy import Connection, Engine, text

_GET = text("SELECT response FROM llm_cache WHERE key = :key AND expires_at > now()")
_PUT = text(
    """
    INSERT INTO llm_cache (key, namespace, response, expires_at)
    VALUES (:key, :namespace, CAST(:response AS jsonb),
            now() + make_interval(secs => CAST(:ttl AS double precision)))
    ON CONFLICT (key) DO UPDATE
    SET response = EXCLUDED.response, created_at = now(), expires_at = EXCLUDED.expires_at
    """
)


class PostgresCacheStore:
    """What CachedLLM talks to. Tests of the cache logic use an in-memory stand-in instead."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def get(self, key: str) -> dict[str, Any] | None:
        with self._engine.connect() as conn:
            return conn.execute(_GET, {"key": key}).scalar_one_or_none()

    def put(self, key: str, namespace: str, response: dict[str, Any], ttl_seconds: int) -> None:
        params = {
            "key": key,
            "namespace": namespace,
            "response": json.dumps(response),
            "ttl": ttl_seconds,
        }
        with self._engine.begin() as conn:
            conn.execute(_PUT, params)


def clear_namespace(conn: Connection, namespace: str) -> int:
    """Delete every row of one namespace, inside the caller's transaction."""
    return conn.execute(
        text("DELETE FROM llm_cache WHERE namespace = :namespace"), {"namespace": namespace}
    ).rowcount


def delete_expired(engine: Engine) -> int:
    with engine.begin() as conn:
        return conn.execute(text("DELETE FROM llm_cache WHERE expires_at <= now()")).rowcount