"""The housekeeping tasks are wired to the right functions, with the settings' values."""

from datetime import timedelta

from app import housekeeping
from app.config import Settings


def settings(**overrides):
    return Settings(_env_file=None, database_url="postgresql+psycopg://unused", **overrides)


def test_the_sweeper_runs_the_three_tasks_with_the_engine_and_the_configured_age(monkeypatch):
    seen = []
    monkeypatch.setattr(
        housekeeping, "expire_pending_approvals", lambda e: seen.append(("expire", e))
    )
    monkeypatch.setattr(
        housekeeping,
        "recover_stuck_invocations",
        lambda e, *, older_than: seen.append(("recover", e, older_than)),
    )
    monkeypatch.setattr(housekeeping, "delete_expired", lambda e: seen.append(("cache", e)))

    sweeper = housekeeping.build_sweeper(settings(recovery_min_age_seconds=120), "ENGINE")
    results = sweeper.run_once()

    assert results == {
        "expire_approvals": "ok",
        "recover_invocations": "ok",
        "cache_cleanup": "ok",
    }
    assert seen == [
        ("expire", "ENGINE"),
        ("recover", "ENGINE", timedelta(seconds=120)),  # never zero: a live worker is left alone
        ("cache", "ENGINE"),
    ]