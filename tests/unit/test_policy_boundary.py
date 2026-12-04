"""Tool code never touches the access system (BRIEF sections 7 and 8, rule 4).

Tools change only the simulated sim_ tables. They must never import the user or group code, and
never write the users, groups, user_groups, document_acl, documents or chunks tables. This reads
the source of every file in app/policy and checks both. It would fail the build if someone later
made a tool "just grant the real group" instead of the simulated one.
"""

import ast
import re
from pathlib import Path

import pytest

POLICY = Path(__file__).resolve().parents[2] / "app" / "policy"

# Authentication and the user, group and demo-user code. The policy package receives the
# signed-in user from its caller and never goes looking for one.
FORBIDDEN_MODULES = (
    "app.db.users",
    "app.db.groups",
    "app.db.demo_users",
    "app.db.seed",
    "app.auth",
)
ACCESS_TABLES = ("users", "groups", "user_groups", "document_acl", "documents", "chunks")

_KEYWORD = r"\b(?:from|join|into|update|table|truncate)\s+(?:only\s+)?"
TOUCHES_ACCESS_TABLE = re.compile(_KEYWORD + "(" + "|".join(ACCESS_TABLES) + r")\b", re.IGNORECASE)
ANY_TABLE = re.compile(_KEYWORD + r"([a-z_][a-z0-9_]*)", re.IGNORECASE)


def _docstring_nodes(tree: ast.AST) -> set[int]:
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            first = node.body[0] if node.body else None
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                found.add(id(first.value))
    return found


def sql_strings(source: str) -> list[str]:
    """Every string in the code except docstrings (prose that merely mentions a table)."""
    tree = ast.parse(source)
    skip = _docstring_nodes(tree)
    return [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in skip
    ]


def forbidden_imports(source: str) -> list[str]:
    bad = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            # "from app.db import users" imports app.db.users, so the names count too.
            names = [node.module or ""] + [f"{node.module}.{alias.name}" for alias in node.names]
        else:
            continue
        bad += [n for n in names for m in FORBIDDEN_MODULES if n == m or n.startswith(m + ".")]
    return bad


def forbidden_sql(source: str) -> list[str]:
    return [m for text in sql_strings(source) for m in TOUCHES_ACCESS_TABLE.findall(text)]


def tables_in_sql(source: str) -> set[str]:
    return {m.lower() for text in sql_strings(source) for m in ANY_TABLE.findall(text)}


POLICY_FILES = sorted(POLICY.glob("*.py"))


def test_the_scan_really_finds_the_policy_files():
    # An empty glob would make every check below pass without checking anything.
    assert {"engine.py", "tools.py", "plans.py", "sim.py"} <= {p.name for p in POLICY_FILES}


@pytest.mark.parametrize("path", POLICY_FILES, ids=lambda p: p.name)
def test_no_policy_file_imports_the_user_group_or_auth_code(path):
    assert forbidden_imports(path.read_text()) == []


@pytest.mark.parametrize("path", POLICY_FILES, ids=lambda p: p.name)
def test_no_policy_file_runs_sql_against_an_access_table(path):
    assert forbidden_sql(path.read_text()) == []


def test_the_simulated_directory_module_touches_only_sim_tables():
    tables = tables_in_sql((POLICY / "sim.py").read_text())

    assert tables  # it does run SQL, so an empty answer would mean the scan is broken
    assert all(t.startswith("sim_") for t in tables), tables


# --- the scanner itself: it must catch what it is meant to catch ------------------------------


@pytest.mark.parametrize(
    "source",
    [
        "from app.db.users import User",
        "import app.auth.passwords",
        "from app.auth import deps",
        "from app.db import users",
        "from app.db import groups as g",
    ],
)
def test_the_import_scan_catches_user_group_and_auth_imports(source):
    assert forbidden_imports(source)


@pytest.mark.parametrize(
    "source",
    ["from app.db.audit import record_audit", "from app.db import runs", "import json"],
)
def test_the_import_scan_allows_the_modules_tools_may_use(source):
    assert forbidden_imports(source) == []


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE user_groups SET group_id = 1",
        "INSERT INTO document_acl (document_id, group_id) VALUES (1, 2)",
        "select * from Users where id = 1",
        "DELETE FROM documents",
        "SELECT 1 FROM sim_accounts a JOIN users u ON u.id = 1",
        "TRUNCATE chunks",
    ],
)
def test_the_sql_scan_catches_writes_and_reads_of_access_tables(sql):
    assert forbidden_sql(f"QUERY = {sql!r}")


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM sim_accounts",
        "UPDATE sim_group_memberships SET sim_group = 'vpn-users'",
        "INSERT INTO audit_events (event_type) VALUES ('x')",
        "UPDATE runs SET status = 'FAILED'",
        "SELECT * FROM users_view",  # a different name that merely starts with a table's name
        "from the database",
    ],
)
def test_the_sql_scan_leaves_other_tables_and_prose_alone(sql):
    assert forbidden_sql(f"QUERY = {sql!r}") == []


def test_docstrings_that_mention_a_table_in_prose_are_not_flagged():
    source = '"""Never update users or delete from documents here."""\nVALUE = 1\n'

    assert forbidden_sql(source) == []