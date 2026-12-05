"""A small background thread for housekeeping (BRIEF section 8, expiry sweep).

    tasks = {"expire_approvals": lambda: expire_pending_approvals(engine)}
    sweeper = Sweeper(tasks, interval_seconds=60)
    sweeper.run_once()   # at start-up, before anything is listed or decided
    sweeper.start()      # then every interval, until stop()

A task that raises is logged by name and kind of error only, and the other tasks still run: the
text of an exception can hold what a user typed, and one broken task must not end the thread.
Each task must be safe to run twice and safe to race a request: the tasks in this project are
single compare-and-set statements, so they are.
"""

import logging
import threading
from collections.abc import Callable
from typing import Any

log = logging.getLogger(__name__)


class Sweeper:
    def __init__(self, tasks: dict[str, Callable[[], Any]], *, interval_seconds: float):
        self._tasks = dict(tasks)
        self._interval = interval_seconds
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    def run_once(self) -> dict[str, str]:
        """Run every task now, in order. Never raises. Returns {task name: "ok" or "failed"}."""
        results = {}
        for name, task in self._tasks.items():
            try:
                changed = task()
            except Exception as exc:
                # Not log.exception: the traceback would print the exception's own text.
                log.error("housekeeping task %s failed (%s)", name, type(exc).__name__)
                results[name] = "failed"
            else:
                if changed:
                    log.info("housekeeping task %s changed %s", name, changed)
                results[name] = "ok"
        return results

    def start(self) -> None:
        """Start the thread. It waits one full interval before its first run. Starting twice is
        harmless: there is still only one thread."""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop.clear()
            self._thread = threading.Thread(target=self._loop, name="tier0-sweeper", daemon=True)
            self._thread.start()

    def _loop(self) -> None:
        # wait() returns True as soon as stop() is called, so a long interval never delays a stop.
        while not self._stop.wait(self._interval):
            self.run_once()

    def stop(self, timeout: float = 5.0) -> bool:
        """Ask the thread to stop and wait for it. True if it has stopped."""
        self._stop.set()
        with self._lock:
            thread = self._thread
        if thread is None:
            return True
        thread.join(timeout)
        return not thread.is_alive()