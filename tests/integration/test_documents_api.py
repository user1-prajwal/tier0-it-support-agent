"""GET /documents/{id} and GET /chunks/{id}: where a citation link goes (BRIEF section 7).

A citation names a document and a chunk. The link must apply the same rule as retrieval: a person
reads a document only if it is active and one of their groups is in its ACL. Anything else is a
404 with one fixed body, so the answer cannot tell "no such document" from "you may not read it".

This is a leakage matrix like the retrieval and chat ones: every user against every document,
through both endpoints, then again after a group removal, a retire and an ACL change, always with
tokens issued BEFORE the change (groups are read fresh on every request, never from the token).
Who may read what is written out by hand so it shares no code with what it checks.
"""

import pytest
from sqlalchemy import text

PASSWORD = "password-for-tests"
USERS = ["alice@demo.local", "bob@demo.local", "carol@demo.local", "dave@demo.local"]
EVERYONE = set(USERS)
BOB, CAROL, DAVE = "bob@demo.local", "carol@demo.local", "dave@demo.local"

DOCS = [
    ("wifi.md", "Wi-Fi guide", "public", "zephyrnet"),
    ("vpn-guide.md", "VPN guide", "internal", "quillgate"),
    ("vpn-admin.md", "VPN admin runbook", "it_restricted", "ironlatch"),
    ("incident.md", "Incident response runbook", "security_restricted", "redflare"),
    ("offboarding.md", "Offboarding checklist", "hr_confidential", "lanternkey"),
]
READERS = {
    "wifi.md": EVERYONE,
    "vpn-guide.md": EVERYONE,
    "vpn-admin.md": {BOB, CAROL},
    "incident.md": {CAROL},
    "offboarding.md": {DAVE},
}
TOKEN_OF = {name: token for name, _, _, token in DOCS}


@pytest.fixture
def env(auth_client, engine, add_document):
    for name, title, classification, token in DOCS:
        add_document(name, title, classification, f"{token} is the key term here. Steps.")
    with engine.connect() as conn:
        ids = {
            row.source_uri: (row.doc_id, row.chunk_id)
            for row in conn.execute(
                text(
                    "SELECT d.source_uri, d.id AS doc_id, min(c.id) AS chunk_id"
                    " FROM documents d JOIN chunks c ON c.document_id = d.id"
                    " GROUP BY d.source_uri, d.id"
                )
            )
        }
    return auth_client, ids


def log_everyone_in(client):
    headers = {}
    for email in USERS:
        login = client.post("/auth/login", json={"email": email, "password": PASSWORD})
        assert login.status_code == 200
        headers[email] = {"Authorization": f"Bearer {login.json()['access_token']}"}
    return headers


def assert_matrix(client, ids, headers, readers):
    """Every user against every document, through both endpoints. Nothing leaks, nothing is lost."""
    missing_doc = client.get("/documents/999999", headers=headers[BOB])
    missing_chunk = client.get("/chunks/999999", headers=headers[BOB])
    assert missing_doc.status_code == missing_chunk.status_code == 404
    pairs = 0
    for email in USERS:
        for name, (doc_id, chunk_id) in ids.items():
            document = client.get(f"/documents/{doc_id}", headers=headers[email])
            chunk = client.get(f"/chunks/{chunk_id}", headers=headers[email])
            pairs += 1
            if email in readers[name]:
                assert document.status_code == 200 and chunk.status_code == 200, (email, name)
                assert TOKEN_OF[name] in document.text and TOKEN_OF[name] in chunk.text
            else:
                assert document.status_code == chunk.status_code == 404, (email, name)
                assert document.json() == missing_doc.json()  # same body as "does not exist"
                assert chunk.json() == missing_chunk.json()
                assert TOKEN_OF[name] not in document.text + chunk.text  # nothing echoed
    assert pairs == len(USERS) * len(DOCS)


def test_baseline_every_user_against_every_document(env):
    client, ids = env
    assert_matrix(client, ids, log_everyone_in(client), READERS)


def test_a_group_removed_after_login_applies_to_the_token_already_issued(env, engine):
    client, ids = env
    headers = log_everyone_in(client)
    with engine.begin() as conn:
        conn.execute(
            text(
                "DELETE FROM user_groups"
                " WHERE user_id = (SELECT id FROM users WHERE email = 'bob@demo.local')"
                " AND group_id = (SELECT id FROM groups WHERE name = 'helpdesk')"
            )
        )
    assert_matrix(client, ids, headers, {**READERS, "vpn-admin.md": {CAROL}})


def test_a_retired_document_is_gone_for_everyone(env, engine):
    client, ids = env
    headers = log_everyone_in(client)
    with engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE documents SET status = 'retired', retired_at = now()"
                " WHERE source_uri = 'offboarding.md'"
            )
        )
    assert_matrix(client, ids, headers, {**READERS, "offboarding.md": set()})


def test_an_acl_change_applies_to_the_next_request(env, engine):
    client, ids = env
    headers = log_everyone_in(client)
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO document_acl (document_id, group_id)"
                " SELECT d.id, g.id FROM documents d, groups g"
                " WHERE d.source_uri = 'incident.md' AND g.name = 'helpdesk'"
            )
        )
        conn.execute(
            text(
                "DELETE FROM document_acl"
                " WHERE document_id = (SELECT id FROM documents WHERE source_uri = 'wifi.md')"
            )
        )
    assert_matrix(client, ids, headers, {**READERS, "incident.md": {BOB, CAROL}, "wifi.md": set()})


def test_a_deactivated_user_is_refused_even_with_a_token_from_before(env, engine):
    client, ids = env
    headers = log_everyone_in(client)
    with engine.begin() as conn:
        conn.execute(text("UPDATE users SET is_active = false WHERE email = 'alice@demo.local'"))
    doc_id, chunk_id = ids["wifi.md"]

    alice = headers["alice@demo.local"]
    assert client.get(f"/documents/{doc_id}", headers=alice).status_code == 401
    assert client.get(f"/chunks/{chunk_id}", headers=alice).status_code == 401


def test_a_document_view_has_the_title_the_label_and_every_section(env):
    client, ids = env
    headers = log_everyone_in(client)
    doc_id, chunk_id = ids["vpn-guide.md"]

    document = client.get(f"/documents/{doc_id}", headers=headers[BOB]).json()
    chunk = client.get(f"/chunks/{chunk_id}", headers=headers[BOB]).json()

    assert set(document) == {"id", "title", "classification", "synthetic", "sections"}
    assert (document["id"], document["title"]) == (doc_id, "VPN guide")
    assert (document["classification"], document["synthetic"]) == ("internal", True)
    (section,) = document["sections"]
    assert set(section) == {"chunk_id", "ordinal", "heading_path", "text"}
    assert section["chunk_id"] == chunk_id and "quillgate" in section["text"]
    assert set(chunk) == {
        "id",
        "document_id",
        "title",
        "classification",
        "ordinal",
        "heading_path",
        "text",
    }
    assert (chunk["id"], chunk["document_id"], chunk["title"]) == (chunk_id, doc_id, "VPN guide")


def test_the_endpoints_need_a_signed_in_user(env):
    client, ids = env
    doc_id, chunk_id = ids["wifi.md"]

    assert client.get(f"/documents/{doc_id}").status_code == 401
    assert client.get(f"/chunks/{chunk_id}").status_code == 401


@pytest.mark.parametrize("bad", ["0", "-1", "abc", str(2**63), "1.5"])
def test_an_id_that_is_not_a_database_id_is_refused_before_it_reaches_the_database(env, bad):
    client, _ = env
    headers = log_everyone_in(client)

    assert client.get(f"/documents/{bad}", headers=headers[BOB]).status_code == 422
    assert client.get(f"/chunks/{bad}", headers=headers[BOB]).status_code == 422