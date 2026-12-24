"""Rules the static UI must keep (BRIEF section 11, "cross-site scripting"). Plain file checks.

The rule: text from the server, a model or a document is put on the page with textContent or a
text node, never as HTML. These tests read the files in static/ and fail if one of them uses a
way of inserting markup, runs inline script, or loads anything from another site. They cannot
prove a page is safe, but they stop the usual mistakes from being added without anyone noticing.
The behaviour of the pages (a hostile answer shown as plain text) was checked in a real browser
by the author of this step; that run is not part of the test suite.
"""

import re
from pathlib import Path

import pytest

from app.ui_headers import CONTENT_SECURITY_POLICY, SECURITY_HEADERS

ROOT = Path(__file__).resolve().parents[2]
STATIC = ROOT / "static"
SCRIPTS = sorted(STATIC.glob("*.js"))
PAGES = sorted(STATIC.glob("*.html"))

# Ways to turn a string into markup or code.
FORBIDDEN_IN_JS = [
    r"\.innerHTML",
    r"\.outerHTML",
    r"insertAdjacentHTML",
    r"document\.write",
    r"\beval\s*\(",
    r"new\s+Function",
    r"setTimeout\s*\(\s*[\"'`]",  # a string passed to setTimeout is run as code
    r"createContextualFragment",
    r"DOMParser",
    r"srcdoc",
    r"javascript:",
]


def code_of(path):
    """A script without its comments (a whole-line or trailing // comment), so that a comment
    that explains the rule is not mistaken for code that breaks it."""
    return re.sub(r"(^|\s)//.*$", "", path.read_text(), flags=re.MULTILINE)


def test_the_ui_files_exist():
    pages = {"index.html", "document.html", "approvals.html", "runs.html"}
    scripts = {"common.js", "chat.js", "document.js", "approvals.js", "runs.js"}
    assert {p.name for p in PAGES} >= pages
    assert {p.name for p in SCRIPTS} >= scripts


def test_no_script_inserts_markup_or_runs_text_as_code():
    found = [
        f"{script.name}: {pattern}"
        for script in SCRIPTS
        for pattern in FORBIDDEN_IN_JS
        if re.search(pattern, code_of(script))
    ]

    assert found == []


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.name)
def test_a_page_has_no_inline_script_handler_style_or_outside_address(page):
    html = page.read_text()

    scripts = re.findall(r"<script\b([^>]*)>", html)
    assert scripts and all('src="' in attrs for attrs in scripts)  # every script is a file
    assert not re.search(r"<script\b[^>]*>\s*[^<\s]", html)  # and none has code between the tags
    assert not re.search(r"\son[a-z]+\s*=", html)  # no onclick= and the like
    assert not re.search(r"\sstyle\s*=", html)  # styles live in style.css
    assert not re.search(r"https?://", html)  # nothing is loaded from another site


@pytest.mark.parametrize("path", SCRIPTS + [STATIC / "style.css"], ids=lambda p: p.name)
def test_no_file_loads_from_another_site(path):
    assert not re.search(r"https?://", path.read_text())


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.name)
def test_every_file_a_page_refers_to_exists(page):
    html = page.read_text()
    for name in re.findall(r'(?:src|href)="([^"#?]+)"', html):
        if name.startswith("data:"):
            continue
        assert (STATIC / name).exists(), f"{page.name} refers to missing {name}"


def test_the_content_security_policy_allows_only_this_server():
    policy = dict(part.strip().split(" ", 1) for part in CONTENT_SECURITY_POLICY.split(";"))

    assert policy["default-src"] == "'none'"
    assert policy["script-src"] == "'self'"  # no 'unsafe-inline', no 'unsafe-eval'
    assert policy["style-src"] == "'self'"
    assert policy["connect-src"] == "'self'"
    assert policy["frame-ancestors"] == "'none'"
    assert "unsafe" not in CONTENT_SECURITY_POLICY
    assert SECURITY_HEADERS["X-Content-Type-Options"] == "nosniff"


def test_the_chat_page_shows_the_notices_the_brief_requires():
    html = (STATIC / "index.html").read_text()

    assert (
        "Your questions are sent to a third-party language-model service after secret "
        "redaction. Do not paste real credentials or personal data."
    ) in html
    assert "SIMULATED" in html and "simulated" in html


def test_the_ticket_form_says_who_can_read_the_ticket_and_waits_for_confirm():
    script = (STATIC / "chat.js").read_text()

    assert "Create a ticket for the helpdesk" in script
    sentence = "This text will be saved in a helpdesk ticket and can be read by helpdesk staff."
    assert sentence in script
    # The ticket is only sent from the Confirm button's handler.
    assert script.count('api("/tickets"') == 1
    assert script.index('api("/tickets"') > script.index('confirm.addEventListener("click"')


def test_the_text_box_limit_matches_the_servers_question_limit():
    chat_source = (ROOT / "app/api/chat.py").read_text()
    page_source = (STATIC / "index.html").read_text()
    server = int(re.search(r"QUESTION_MAX = (\d+)", chat_source)[1])
    page = int(re.search(r'id="question"[^>]*maxlength="(\d+)"', page_source)[1])

    assert page == server


def test_a_decision_is_sent_only_from_a_button_and_says_nothing_about_who_decides():
    script = code_of(STATIC / "approvals.js")

    assert script.count("/decision`") == 1  # one place sends a decision
    assert script.index("/decision`") > script.index("async function decide")
    assert 'addEventListener("click", () => decide(' in script  # and only a click starts it
    body = re.search(r"body: \{(.*?)\}", script)[1]
    assert "decision" in body and "note" in body
    assert not re.search(r"user|approver|role|email", body)  # the server uses the sign-in


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.name)
def test_every_page_links_to_the_approvals_and_runs_pages(page):
    html = page.read_text()

    assert 'href="approvals.html"' in html and 'href="runs.html"' in html


def test_the_runs_page_only_reads():
    script = code_of(STATIC / "runs.js")

    assert "method" not in script  # api() sends GET unless a method is given
    assert not re.search(r"POST|PUT|PATCH|DELETE", script)
    assert script.count("api(") == 2  # the list and one run