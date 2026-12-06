"""Which background tasks the app runs, and with what settings (BRIEF section 8).

Three tasks, each safe to run twice and safe to race a request:
    expire_approvals     close requests nobody decided in time (the requester is told: expired)
    recover_invocations  mark a tool call stuck in EXECUTING as UNCERTAIN. Never re-run it. The
                         age is never zero, so a call that is simply still running is left alone,
                         and it does not matter how many app processes are running
    cache_cleanup        delete answer-cache rows past their expiry
"""

from datetime import timedelta

from sqlalchemy import Engine

from app.config import Settings
from app.db.llm_cache import delete_expired
from app.maintenance import Sweeper
from app.policy.approvals import expire_pending_approvals
from app.policy.recovery import recover_stuck_invocations


def build_sweeper(settings: Settings, engine: Engine) -> Sweeper:
    older_than = timedelta(seconds=settings.recovery_min_age_seconds)
    tasks = {
        "expire_approvals": lambda: expire_pending_approvals(engine),
        "recover_invocations": lambda: recover_stuck_invocations(engine, older_than=older_than),
        "cache_cleanup": lambda: delete_expired(engine),
    }
    return Sweeper(tasks, interval_seconds=settings.sweep_interval_seconds)