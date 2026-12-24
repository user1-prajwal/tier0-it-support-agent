"""A cheap secret scan over every file git tracks (BRIEF section 11: "CI secret scan step").

It looks for the shapes of real keys and for a committed .env. It cannot find a secret that has no
recognisable shape, so it is a safety net and not a promise that the repository holds no secret.
No scanning tool is added: this is a test, so `make test` and CI both run it.
"""

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

# Shapes of real credentials. Each needs a long random-looking tail, so a short placeholder such
# as "gsk_..." in a comment does not match.
SECRET_SHAPES = {
    "Groq key": re.compile(r"gsk_[A-Za-z0-9]{20,}"),
    "Google API key": re.compile(r"AIza[0-9A-Za-z_-]{35}"),
    "OpenAI-style key": re.compile(r"sk-[A-Za-z0-9]{20,}"),
    "GitHub token": re.compile(r"gh[pousr]_[A-Za-z0-9]{30,}"),
    "Slack token": re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}"),
    "AWS access key id": re.compile(r"AKIA[0-9A-Z]{16}"),
    "private key block": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
}

def tracked_files() -> list[str]:
    try:
        out = subprocess.run(
            # Tracked files plus new files not yet added (but not ignored ones, such as .env).
            ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
            cwd=ROOT, capture_output=True, text=True, check=True
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("not a git checkout, so there is no list of tracked files")
    return out.splitlines()


def findings(name: str, text: str) -> list[str]:
    return [label for label, shape in SECRET_SHAPES.items() if shape.search(text)] if name else []


def test_the_scan_recognises_the_shapes_it_is_looking_for():
    fake = "gsk_" + "a1B2" * 8  # built in two pieces so this file does not contain a match itself

    assert findings("x", f"GROQ_API_KEY={fake}") == ["Groq key"]
    assert findings("x", "GROQ_API_KEY=paste_your_actual_key_here") == []


def test_no_tracked_file_holds_a_key_shaped_string_and_dot_env_is_not_tracked():
    files = tracked_files()
    assert ".env" not in files  # the real settings file stays on the owner's computer

    hits = []
    for name in files:
        try:
            text = (ROOT / name).read_text()
        except (UnicodeDecodeError, FileNotFoundError, IsADirectoryError):
            continue  # a binary file, or one deleted but not yet committed
        hits += [f"{name}: {label}" for label in findings(name, text)]

    assert hits == []