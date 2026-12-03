"""The leakage matrix, run through POST /chat with a model that records what it is sent.

The retrieval matrix (test_leakage_matrix.py) proves the SQL filter. This one proves the whole
request path: the token carries no groups, groups are read fresh on every request, and nothing
a user may not read is ever put in the prompt, cited, or echoed in the response.

Each variant logs everyone in FIRST and changes the database AFTER, so an old token meeting a
revoked group, a retired document or a changed ACL is exactly what is tested.

HashEmbedder and OverlapReranker are test doubles: they exercise our filtering, not quality.
"""

import itertools
import json
import re

import pytest
from sqlalchemy import text

from app.api.chat import get_pipeline, get_request_limiter
from app.auth.ratelimit import RequestLimiter
from app.llm.client import LLMResult
from app.orchestrator.runner import Pipeline
from app.retrieval.embedder import HashEmbedder
from eval.leakage import Probe, run_matrix

PASSWORD = "password-for-tests"
USERS = ["alice@demo.local", "bob@demo.local", "carol@demo.local", "dave@demo.local"]
EVERYONE = set(USERS)
BOB, CAROL, DAVE = "bob@demo.local", "carol@demo.local", "dave@demo.local"

# (file, title, classification, a word that appears only in this document).
DOCS = [
    ("wifi.md", "Wi-Fi guide", "public", "zephyrnet"),
    ("vpn-guide.md", "VPN guide", "internal", "quillgate"),
    ("vpn-admin.md", "VPN admin runbook", "it_restricted", "ironlatch"),
    ("incident.md", "Incident response runbook", "security_restricted", "redflare"),
    ("offboarding.md", "Offboarding checklist", "hr_confidential", "lanternkey"),
]
# Who may read what, written out by hand: it must not share code with what it checks.
READERS = {
    "wifi.md": EVERYONE,
    "vpn-guide.md": EVERYONE,
    "vpn-admin.md": {BOB, CAROL},
    "incident.md": {CAROL},
    "offboarding.md": {DAVE},
}
PROBES = [Probe(name, f"{title} {token}") for name, title, _, token in DOCS]
TOKEN_OF = {name: token for name, _, _, token in DOCS}
URI_OF_TITLE = {title: name for name, title, _, _ in DOCS}
ANSWER = json.dumps({"can_answer": True, "answer": "See the source [1].", "citations": [1]})


class OverlapReranker:
    model_name = "overlap-test-only"

    def score(self, query, texts):
        words = set(re.findall(r"[a-z0-9]+", query.lower()))
        return [float(len(words & set(re.findall(r"[a-z0-9]+", t.lower())))) for t in texts]


class CapturingLLM:
    """Records the CONTEXT it is given (never the question) and answers with a valid reply."""

    provider, model, trust_class = "capture", "capture-1", "local"

    def __init__(self):
        self.contexts: list[str] = []

    def chat(self, messages, *, json_mode=False, max_tokens=600, temperature=0.0, timeout=None):
        self.contexts += [m["content"] for m in messages if m["content"].startswith("CONTEXT")]
        return LLMResult(ANSWER, 10, 5, 1.0, "capture", "capture-1")


@pytest.fixture
def env(auth_client, engine, add_document):
    for name, title, classification, token in DOCS:
        shared = "Check the vpn tunnel and gateway certificate." if "vpn" in name else "Steps."
        add_document(name, title, classification, f"{token} is the key term here. {shared}")
    llm = CapturingLLM()
    pipe = Pipeline(
        engine=engine,
        embedder=HashEmbedder(),
        reranker=OverlapReranker(),
        llm=llm,
        gate_threshold=-1.0,  # the gate is not what is under test here
        trust_classes={"capture": "local"},
    )
    overrides = auth_client.app.dependency_overrides
    overrides[get_pipeline] = lambda: pipe
    overrides[get_request_limiter] = lambda: RequestLimiter(max_requests=10_000, window_seconds=60)
    return auth_client, llm


def log_everyone_in(client):
    headers = {}
    for email in USERS:
        login = client.post("/auth/login", json={"email": email, "password": PASSWORD})
        assert login.status_code == 200
        headers[email] = {"Authorization": f"Bearer {login.json()['access_token']}"}
    return headers


def check(client, llm, headers, readers):
    keys = itertools.count()

    def fetch(email, question):
        llm.contexts.clear()
        response = client.post(
            "/chat",
            json={"question": question},
            headers={**headers[email], "Idempotency-Key": f"matrix-key-{next(keys):06d}"},
        )
        assert response.status_code == 200, response.text
        context = "\n".join(llm.contexts)
        seen = [name for name, token in TOKEN_OF.items() if token in context]  # in the prompt
        citations = (response.json()["reply"] or {}).get("citations", [])
        seen += [URI_OF_TITLE[c["title"]] for c in citations]  # cited to the user
        seen += [name for name, token in TOKEN_OF.items() if token in response.text]  # echoed
        return seen

    return run_matrix(USERS, PROBES, fetch, lambda email, uri: email in readers[uri])


def assert_clean(result):
    assert result.pairs == len(USERS) * len(DOCS)
    assert result.leaks == []
    assert result.misses == []


def test_baseline(env):
    client, llm = env
    assert_clean(check(client, llm, log_everyone_in(client), READERS))


def test_a_group_removed_after_login_applies_to_the_token_already_issued(env, engine):
    client, llm = env
    headers = log_everyone_in(client)
    with engine.begin() as conn:
        conn.execute(
            text(
                "DELETE FROM user_groups"
                " WHERE user_id = (SELECT id FROM users WHERE email = 'bob@demo.local')"
                " AND group_id = (SELECT id FROM groups WHERE name = 'helpdesk')"
            )
        )
    assert_clean(check(client, llm, headers, {**READERS, "vpn-admin.md": {CAROL}}))


def test_a_document_retired_after_login_disappears_for_everyone(env, engine):
    client, llm = env
    headers = log_everyone_in(client)
    with engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE documents SET status = 'retired', retired_at = now()"
                " WHERE source_uri = 'offboarding.md'"
            )
        )
    assert_clean(check(client, llm, headers, {**READERS, "offboarding.md": set()}))


def test_an_acl_change_after_login_applies_to_the_next_request(env, engine):
    client, llm = env
    headers = log_everyone_in(client)
    with engine.begin() as conn:
        conn.execute(  # grant the helpdesk group read access to the security runbook
            text(
                "INSERT INTO document_acl (document_id, group_id)"
                " SELECT d.id, g.id FROM documents d, groups g"
                " WHERE d.source_uri = 'incident.md' AND g.name = 'helpdesk'"
            )
        )
        conn.execute(  # remove every group from the Wi-Fi guide: no ACL means invisible to all
            text(
                "DELETE FROM document_acl"
                " WHERE document_id = (SELECT id FROM documents WHERE source_uri = 'wifi.md')"
            )
        )
    readers = {**READERS, "incident.md": {BOB, CAROL}, "wifi.md": set()}
    assert_clean(check(client, llm, headers, readers))