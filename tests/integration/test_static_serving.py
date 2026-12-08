"""The UI is served by the app with its security headers, and the API is not hidden by it."""

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.ui_headers import SECURITY_HEADERS


@pytest.fixture
def client(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    return TestClient(create_app())


def test_the_home_address_leads_to_the_chat_page(client):
    response = client.get("/", follow_redirects=False)

    assert response.status_code in (302, 307)
    assert response.headers["location"] == "/ui/"


@pytest.mark.parametrize("path", ["/ui/", "/ui/index.html", "/ui/document.html"])
def test_a_page_is_served_with_the_security_headers(client, path):
    response = client.get(path)

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    for name, value in SECURITY_HEADERS.items():
        assert response.headers[name] == value


@pytest.mark.parametrize("name", ["common.js", "chat.js", "document.js"])
def test_a_script_is_served_as_javascript_with_the_security_headers(client, name):
    response = client.get(f"/ui/{name}")

    assert response.status_code == 200
    assert "javascript" in response.headers["content-type"]
    assert response.headers["content-security-policy"] == (
        SECURITY_HEADERS["Content-Security-Policy"]
    )


def test_a_file_outside_the_static_folder_cannot_be_reached(client):
    for path in ("/ui/%2e%2e/app/config.py", "/ui/../app/config.py", "/ui/..%2fapp%2fconfig.py"):
        assert client.get(path).status_code == 404
    assert client.get("/ui/nothing-here.js").status_code == 404


def test_the_api_is_still_reached_first(client):
    assert client.get("/health").json() == {"status": "ok"}