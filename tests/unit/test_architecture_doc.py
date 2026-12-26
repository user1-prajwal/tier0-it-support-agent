"""docs/ARCHITECTURE.md must keep matching the repository.

A map that names a file that is gone, or leaves out a file that was added, is worse than no map.
Three checks, all reading plain files (no database, no network):
  1. the diagram is a Mermaid block that is opened and closed;
  2. every repository path the page writes in backticks exists;
  3. every Python file under app/ is named somewhere on the page.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOC = (ROOT / "docs" / "ARCHITECTURE.md").read_text(encoding="utf-8")

PATH_ROOTS = (
    "app/",
    "static/",
    "migrations/",
    "eval/",
    "scripts/",
    "docs/",
    "tests/",
    "corpus/",
)
BACKTICKED = re.compile(r"`([^`\n]+)`")


def test_the_diagram_is_a_mermaid_block_that_is_closed() -> None:
    assert DOC.count("```") % 2 == 0, "a code fence is opened and never closed"
    start = DOC.index("```mermaid")
    end = DOC.index("```", start + len("```mermaid"))
    block = DOC[start:end]
    assert "flowchart TD" in block
    for node in ("AUTH", "ORCH", "RET", "POL", "LLM", "PG"):
        assert node in block, f"the diagram lost its {node} node"


def test_every_path_written_in_backticks_exists() -> None:
    missing = []
    for token in BACKTICKED.findall(DOC):
        if not token.startswith(PATH_ROOTS) or " " in token or "{" in token:
            continue
        if not (ROOT / token).exists():
            missing.append(token)
    assert not missing, f"ARCHITECTURE.md names paths that do not exist: {sorted(set(missing))}"


def test_every_app_module_is_named_on_the_page() -> None:
    modules = sorted(
        p.name for p in (ROOT / "app").rglob("*.py") if p.name != "__init__.py"
    )
    not_named = [name for name in modules if f"`{name}`" not in DOC and f"/{name}`" not in DOC]
    assert not not_named, f"ARCHITECTURE.md never mentions: {not_named}"