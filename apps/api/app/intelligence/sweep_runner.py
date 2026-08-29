"""In-process job runner: a single daemon thread that drains queued
live_market_sweep and workspace_build jobs so results land within seconds of
being requested, without any external scheduler. The cron worker
(world/worker.py) can also process these jobs — claims go through the same
SKIP LOCKED queue, so the two never double-run one job. Never active in
tests."""
from __future__ import annotations

import threading
import time

from ..config import settings

# a fresh job is committed by the REQUEST transaction after enqueue; the
# runner's own session can only claim it once that commit lands
_CLAIM_DELAY_SECONDS = 2.0

_lock = threading.Lock()
_running = False


def kick() -> bool:
    """Start the drain thread unless one is already running."""
    global _running
    if settings.app_env == "test":
        return False
    with _lock:
        if _running:
            return False
        _running = True
    threading.Thread(target=_drain, daemon=True, name="live-sweep-runner").start()
    return True


def _drain() -> None:
    global _running
    try:
        time.sleep(_CLAIM_DELAY_SECONDS)
        from ..db import SessionLocal
        from ..world import jobs
        from .sweep import run_live_market_sweep
        from .workspace_snapshot import run_workspace_build
        handlers = {"live_market_sweep": run_live_market_sweep,
                    "workspace_build": run_workspace_build}
        with SessionLocal() as db:
            while True:
                job = jobs.claim(db, list(handlers))
                if not job:
                    break
                # persist the claim first: a handler crash then rolls back to
                # a counted attempt, not to an unclaimed job (no retry loop)
                db.commit()
                try:
                    meta = handlers[job.job_type](db, job)
                    jobs.complete(db, job, meta)
                except Exception as e:   # one bad job must not kill the drain
                    db.rollback()
                    jobs.fail(db, job, str(e))
                db.commit()
    finally:
        with _lock:
            _running = False
