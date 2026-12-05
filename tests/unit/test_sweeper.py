"""The background sweeper (BRIEF section 8, expiry sweep): a small thread that runs housekeeping
tasks every N seconds. It must never die because one task failed, never repeat an error's text
in the log (that text can hold what a user typed), and stop promptly when asked.

No database here: the tasks are plain functions.
"""

import logging
import threading
import time

from app.maintenance import Sweeper


def test_run_once_runs_every_task_in_order_and_reports_each():
    calls = []
    sweeper = Sweeper(
        {"first": lambda: calls.append("first") or 1, "second": lambda: calls.append("second")},
        interval_seconds=60,
    )

    assert sweeper.run_once() == {"first": "ok", "second": "ok"}
    assert calls == ["first", "second"]


def test_a_failing_task_does_not_stop_the_others_and_is_not_raised():
    calls = []

    def broken():
        raise RuntimeError("password=hunter2")

    sweeper = Sweeper(
        {"broken": broken, "after": lambda: calls.append("after")}, interval_seconds=60
    )

    assert sweeper.run_once() == {"broken": "failed", "after": "ok"}
    assert calls == ["after"]


def test_the_log_names_the_failed_task_but_never_the_error_text(caplog):
    def broken():
        raise RuntimeError("password=hunter2")

    with caplog.at_level(logging.DEBUG):
        Sweeper({"expire_approvals": broken}, interval_seconds=60).run_once()

    assert "expire_approvals" in caplog.text
    assert "hunter2" not in caplog.text  # neither in the message nor in a traceback


def test_the_thread_repeats_the_tasks_until_it_is_stopped():
    calls, enough = [], threading.Event()

    def task():
        calls.append(1)
        if len(calls) >= 3:
            enough.set()

    sweeper = Sweeper({"t": task}, interval_seconds=0.01)
    sweeper.start()
    assert enough.wait(5)

    assert sweeper.stop(timeout=5) is True
    settled = len(calls)
    time.sleep(0.1)
    assert len(calls) == settled  # nothing runs after stop


def test_stop_returns_promptly_even_when_the_interval_is_long():
    sweeper = Sweeper({"t": lambda: None}, interval_seconds=3600)
    sweeper.start()

    started = time.monotonic()
    assert sweeper.stop(timeout=5) is True

    assert time.monotonic() - started < 2  # it does not sleep out the hour


def test_the_thread_waits_a_full_interval_before_its_first_run():
    # The caller runs run_once() itself at start-up (before anything is listed or decided), so
    # the thread must not run the tasks a second time at once.
    calls = []
    sweeper = Sweeper({"t": lambda: calls.append(1)}, interval_seconds=3600)
    sweeper.start()
    time.sleep(0.05)
    sweeper.stop(timeout=5)

    assert calls == []


def test_starting_twice_still_means_one_thread():
    seen = set()
    sweeper = Sweeper({"t": lambda: seen.add(threading.get_ident())}, interval_seconds=0.01)

    sweeper.start()
    sweeper.start()
    time.sleep(0.15)
    sweeper.stop(timeout=5)

    assert len(seen) == 1