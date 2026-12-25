"""Deployment files: the app container gets its settings at run time, and no secret is baked in.

Plain text checks (no YAML library is an approved dependency). They guard one mistake that already
happened: the app container did not receive LLM_PROVIDER or GROQ_API_KEY, so every question got
"The answer service is not configured."
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def app_service_lines():
    lines = (ROOT / "docker-compose.yml").read_text().splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("  app:"))
    end = next((i for i in range(start + 1, len(lines)) if lines[i][:3].strip()), len(lines))
    return [line.strip() for line in lines[start:end]]


def test_the_app_container_reads_its_settings_from_dot_env_at_run_time():
    assert "env_file: .env" in app_service_lines()


def test_the_database_address_is_set_for_the_container_not_taken_from_dot_env():
    # .env says localhost (for tools on the host). Inside the container the database is "db".
    (line,) = [x for x in app_service_lines() if x.startswith("DATABASE_URL:")]
    assert "@db:5432" in line


def test_dot_env_never_enters_the_image_and_no_key_is_written_in_a_deploy_file():
    assert ".env" in (ROOT / ".dockerignore").read_text().splitlines()
    for name in ("Dockerfile", "docker-compose.yml"):
        text = (ROOT / name).read_text()
        assert "COPY .env" not in text and "COPY . " not in text
        assert "gsk_" not in text  # the prefix of a Groq key


def test_make_demo_runs_every_setup_step_in_order_inside_the_containers():
    makefile = (ROOT / "Makefile").read_text()
    recipe = makefile.split("\ndemo:", 1)[1].split("\n\n", 1)[0]
    steps = [
        "alembic upgrade head",
        "python -m app.db.seed",
        "python -m app.ingest.cli corpus",
        "python -m app.warmup",
    ]

    positions = [recipe.index(f"docker compose run --rm app {step}") for step in steps]

    assert positions == sorted(positions)  # migrate, then seed, then ingest, then warm up
    # The documents are mounted read-only, so the container can read but never change them.
    assert any(line.startswith("- ./corpus:/srv/corpus:ro") for line in app_service_lines())


def test_ci_brings_up_the_demo_from_a_clean_checkout_and_smoke_tests_it():
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text()

    assert ci.index("run: make demo") < ci.index("run: make smoke")
    assert "secrets." not in ci  # CI is never given a provider key, so it cannot call a live model


def test_the_base_image_is_pinned_by_digest_and_the_app_container_is_locked_down():
    first_line = (ROOT / "Dockerfile").read_text().splitlines()[0]
    lines = app_service_lines()

    assert re.fullmatch(r"FROM python:3\.12-slim-bookworm@sha256:[0-9a-f]{64}", first_line)
    assert any(line.startswith("- no-new-privileges:true") for line in lines)
    assert "cap_drop:" in lines and any(line.startswith("- ALL") for line in lines)