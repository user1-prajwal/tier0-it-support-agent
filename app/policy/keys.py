"""Fingerprints of an action (BRIEF section 8). Pure functions: no database, no model.

args_hash covers the arguments alone. An approval stores it, so an approval can never be used
for different arguments.

invocation_key also covers the run and the tool. It is the idempotency key of the invocation:
a retried step computes the same key, finds the same row and cannot create a second one.
"""

import hashlib
import json
from typing import Any


def canonical_json(value: Any) -> str:
    """One exact text for one value: sorted keys, no spaces, so key order never matters."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def args_hash(args: dict[str, Any]) -> str:
    return _sha256(canonical_json(args))


def invocation_key(run_id: int, tool: str, args: dict[str, Any]) -> str:
    return _sha256(f"{run_id}|{tool}|{canonical_json(args)}")