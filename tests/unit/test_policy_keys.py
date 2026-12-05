"""The two fingerprints of an action (BRIEF section 8, idempotency and approval binding).

args_hash fingerprints the arguments alone: an approval is bound to it. invocation_key also
includes the run and the tool: it is the key that makes a retried step find the same invocation.
The expected values are computed here by hand from literal text, not with the code under test.
"""

import hashlib

import pytest

from app.policy.keys import args_hash, canonical_json, invocation_key


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def test_canonical_json_sorts_keys_and_has_no_spaces():
    assert canonical_json({"b": 1, "a": [True, None, "x"]}) == '{"a":[true,null,"x"],"b":1}'


def test_canonical_json_keeps_non_ascii_text_as_it_is():
    assert canonical_json({"summary": "Drücker kaputt"}) == '{"summary":"Drücker kaputt"}'


def test_args_hash_is_the_sha256_of_the_canonical_text():
    assert args_hash({"username": "alice"}) == sha('{"username":"alice"}')


def test_invocation_key_is_sha256_of_run_tool_and_canonical_args():
    key = invocation_key(7, "unlock_account", {"username": "alice"})

    assert key == sha('7|unlock_account|{"username":"alice"}')
    assert len(key) == 64  # the column is CHECKed to exactly 64 characters


def test_the_order_of_keys_does_not_change_either_fingerprint():
    one = {"summary": "s", "description": "d", "category": "other"}
    two = {"category": "other", "description": "d", "summary": "s"}

    assert args_hash(one) == args_hash(two)
    assert invocation_key(1, "create_ticket", one) == invocation_key(1, "create_ticket", two)


@pytest.mark.parametrize(
    ("run_id", "tool", "args"),
    [
        (8, "unlock_account", {"username": "alice"}),  # another run
        (7, "get_account_status", {"username": "alice"}),  # another tool
        (7, "unlock_account", {"username": "bob"}),  # another argument value
        (7, "unlock_account", {"username": "alice", "x": 1}),  # an extra argument
    ],
)
def test_any_change_to_run_tool_or_arguments_changes_the_key(run_id, tool, args):
    base = invocation_key(7, "unlock_account", {"username": "alice"})

    assert invocation_key(run_id, tool, args) != base


def test_the_approval_fingerprint_ignores_the_run_but_the_key_does_not():
    args = {"username": "alice"}

    assert args_hash(args) == args_hash(dict(args))
    assert invocation_key(1, "unlock_account", args) != invocation_key(2, "unlock_account", args)


def test_a_number_and_the_same_digits_as_text_are_different_arguments():
    # The ticket id 7 and the text "7" must not share a fingerprint.
    assert args_hash({"ticket_id": 7}) != args_hash({"ticket_id": "7"})