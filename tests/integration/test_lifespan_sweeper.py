"""The housekeeping thread is tied to the app's start and stop.

These tests enter the app's lifespan directly. The other API tests never do (their client is not
used as a context manager), so they never start a thread.
"""

import asyncio
import threading
import time
from datetime import timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from app import main
from app.config import Settings
from app.db.runs import create_or_get_run
from app.db.seed import seed_demo_users
from app.db.users import get_user_by_email
from app.policy.approvals import request_approval
from app.policy.sim import seed_sim

SECRET = "a-test-secret-that-is-at-least-32-characters-long"


@pytest.fixture
def w(engine, clean_db):
    seed_demo_users(engine, "password-for-tests")
    seed_sim(engine)
    return SimpleNamespace(alice=get_user_by_email(engine, "alice@demo.local"))


def configure(monkeypatch, engine, **overrides):
    s = Settings(
        _env_file=None,
        database_url="postgresql+psycopg://unused",
        jwt_secret=SECRET,
        **overrides,
    )
    monkeypatch.setattr(main, "get_settings", lambda: s)
    monkeypatch.setattr(main, "get_engine", lambda: engine)


def overdue_approval(engine, w, tag, make_overdue):
    run, _ = create_or_get_run(
        engine,
        user_id=w.alice.id,
        idempotency_key=f"lifespan-{tag}-0001",
        question="a question",
        request_hash=f"hash-{tag}",
    )
    approval = request_approval(
        engine,
        w.alice,
        run.id,
        "unlock_account",
        {"username": "alice"},
        ttl=timedelta(hours=24),
    )
    make_overdue(approval.id)  # now it is overdue
    return approval.id


def status_of(engine, approval_id):
    with engine.connect() as conn:
        return conn.execute(
            text("SELECT status FROM approvals WHERE id = :id"), {"id": approval_id}
        ).scalar()


def wait_for(check, seconds=5.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if check():
            return True
        time.sleep(0.02)
    return False


def sweeper_threads():
    return [t for t in threading.enumerate() if t.name == "tier0-sweeper" and t.is_alive()]


def serve(during):
    """Enter the app's lifespan, run `during` while it is up, leave it, return what it returned."""

    async def go():
        async with main.lifespan(main.create_app()):
            return await asyncio.to_thread(during)

    return asyncio.run(go())


def test_start_up_runs_the_housekeeping_once_before_serving(engine, w, monkeypatch, make_overdue):
    approval_id = overdue_approval(engine, w, "startup", make_overdue)
    # An interval of an hour: the thread cannot have done this, only the start-up run can.
    configure(monkeypatch, engine, sweep_interval_seconds=3600)

    seen = serve(lambda: status_of(engine, approval_id))

    assert seen == "EXPIRED"


def test_the_thread_keeps_sweeping_while_the_app_runs_and_stops_with_it(
    engine, w, monkeypatch, make_overdue
):
    configure(monkeypatch, engine, sweep_interval_seconds=0.05)

    def during():
        assert len(sweeper_threads()) == 1
        approval_id = overdue_approval(engine, w, "later", make_overdue)  # made AFTER start-up
        return wait_for(lambda: status_of(engine, approval_id) == "EXPIRED")

    assert serve(during) is True
    assert sweeper_threads() == []  # leaving the lifespan stopped it


def test_the_sweeper_can_be_switched_off(engine, w, monkeypatch, make_overdue):
    approval_id = overdue_approval(engine, w, "off", make_overdue)
    configure(monkeypatch, engine, background_sweeper=False, sweep_interval_seconds=0.05)

    def during():
        time.sleep(0.3)  # several intervals, if there were a thread
        return sweeper_threads(), status_of(engine, approval_id)

    threads, status = serve(during)

    assert threads == [] and status == "PENDING"


def test_a_missing_signing_secret_still_stops_start_up_before_any_thread(engine, monkeypatch):
    s = Settings(_env_file=None, database_url="postgresql+psycopg://unused", jwt_secret=None)
    monkeypatch.setattr(main, "get_settings", lambda: s)
    monkeypatch.setattr(main, "get_engine", lambda: engine)

    with pytest.raises(ValueError, match="JWT secret"):
        serve(lambda: None)

    assert sweeper_threads() == []