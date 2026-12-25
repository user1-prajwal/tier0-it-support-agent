"""Every test that docs/THREAT_MODEL.md names must exist (BRIEF section 14: rows point to tests).

This proves the reference is not stale or mistyped. It cannot prove the named test is a good one.
"""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT / "docs" / "THREAT_MODEL.md"
REFERENCE = re.compile(r"`(tests/[\w/]+\.py)::(test_\w+)`")


def references():
    return sorted(set(REFERENCE.findall(DOC.read_text())))


def test_the_document_names_tests_for_every_row_that_has_evidence():
    text = DOC.read_text()
    sections = re.split(r"^### (T\d+)\.", text, flags=re.M)[1:]
    by_row = dict(zip(sections[::2], sections[1::2], strict=True))
    without = [row for row, body in by_row.items() if not REFERENCE.search(body)]

    # These rows say plainly that no test exists, and why.
    assert without == ["T15", "T22"]


@pytest.mark.parametrize(("path", "name"), references())
def test_every_test_the_threat_model_names_exists(path, name):
    source = (ROOT / path).read_text()

    assert re.search(rf"^\s*(async )?def {name}\(", source, flags=re.M), f"{path} has no {name}"