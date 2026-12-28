"""The README is the first thing a reader sees, so it must not drift from the repository.

Plain-file checks only (no database, no network):
  1. no placeholder is left, and none of the words the build brief forbids appears;
  2. the diagram is the same one as in docs/ARCHITECTURE.md;
  3. the sections the build brief asks for are all there;
  4. every file the README links to or names in backticks exists;
  5. every result in the README is in docs/EVAL.md, which is generated from eval_runs rows.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
README = (ROOT / "README.md").read_text(encoding="utf-8")
ARCHITECTURE = (ROOT / "docs" / "ARCHITECTURE.md").read_text(encoding="utf-8")

FORBIDDEN = ("secure", "enterprise-grade", "production-ready")
SECTIONS = (
    "## Architecture",
    "## Quick start",
    "## What is simulated",
    "## Results",
    "## Security model",
    "## Limitations and non-goals",
    "## Tests and evaluation",
    "## Corpus: sources and licences",
)
EVAL = (ROOT / "docs" / "EVAL.md").read_text(encoding="utf-8")
RESULTS = README[README.index("## Results") : README.index("## Security model")]
# Fractions, three-decimal scores, one-decimal percentages and millisecond timings.
FIGURE = r"(?<![\w./])(?:\d+/\d+|\d+\.\d{3}|\d+\.\d%|\d+\.\d ms)(?![\w/])"
PATH_ROOTS = ("app/", "static/", "migrations/", "eval/", "scripts/", "docs/", "tests/", "corpus/")


def _mermaid(text: str) -> str:
    start = text.index("```mermaid")
    return text[start : text.index("```", start + len("```mermaid"))]


def test_no_placeholder_is_left_and_no_forbidden_word_is_used() -> None:
    assert "[FILL" not in README and "TODO" not in README
    lowered = README.lower()
    found = [word for word in FORBIDDEN if word in lowered]
    assert not found, f"the README uses words the brief forbids: {found}"


def test_the_diagram_is_the_one_in_the_architecture_page() -> None:
    assert _mermaid(README) == _mermaid(ARCHITECTURE)


def test_every_required_section_is_present() -> None:
    missing = [heading for heading in SECTIONS if heading not in README]
    assert not missing, f"the README lost sections: {missing}"


def test_every_linked_or_named_file_exists() -> None:
    links = [m for m in re.findall(r"\]\(([^)]+)\)", README) if not m.startswith("http")]
    named = [
        t
        for t in re.findall(r"`([^`\n]+)`", README)
        if t.startswith(PATH_ROOTS) and " " not in t
    ]
    missing = [p for p in links + named if not (ROOT / p).exists()]
    assert not missing, f"the README names files that do not exist: {sorted(set(missing))}"


def test_every_row_cited_in_the_results_is_in_the_report_with_the_same_commit() -> None:
    cited = re.findall(r"row (\d+),\s+commit `([0-9a-f]{7})`", RESULTS)
    assert len(cited) == len(re.findall(r"\brow \d+", RESULTS)), "a row is cited without a commit"
    wrong = [
        (row, commit)
        for row, commit in cited
        if not re.search(rf"^\| {row} \|.*`{commit}`", EVAL, re.MULTILINE)
    ]
    assert cited and not wrong, f"rows and commits that docs/EVAL.md does not list: {wrong}"


def test_every_figure_in_the_results_is_in_the_report() -> None:
    figures = {f.removesuffix(" ms") for f in re.findall(FIGURE, RESULTS)}
    missing = sorted(f for f in figures if f not in EVAL)
    assert figures and not missing, f"figures that docs/EVAL.md does not have: {missing}"
