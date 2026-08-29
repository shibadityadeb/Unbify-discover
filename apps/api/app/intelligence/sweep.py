"""The live-market sweep as a JOB: run one session's queued queries against
the live market, then recompute that session's recommendations so the cache
holds evidence-complete results. The request path never waits on this — it
enqueues, answers from stored evidence, and this handler replaces the cache
when the sweep lands."""
from __future__ import annotations

from sqlalchemy.orm import Session

from ..models import DiscoverSession, IntelligenceJob
from . import market


def run_live_market_sweep(db: Session, job: IntelligenceJob) -> dict:
    scope = job.scope or {}
    geography = scope.get("geography") or "*"
    queries = list(scope.get("queries") or [])
    runs = []
    for q in queries:
        runs.append({"query": q, **market.search(db, q, geography)})
    recomputed = False
    session = db.get(DiscoverSession, scope.get("sessionId") or "")
    if session is not None:
        from . import pipeline
        pipeline.run(db, session, force=True, sweep="inline")
        recomputed = True
        # fresh market evidence should reach the prepared workspace promptly,
        # not wait out the snapshot TTL (no-op before the workspace exists)
        from . import workspace_snapshot as ws_snap
        ws_snap.request_build(db, session, reason="market_sweep", force=True)
    return {"queries": len(queries),
            "postings": sum(r.get("postings") or 0 for r in runs),
            "failed": sum(1 for r in runs if not r.get("ok")),
            "recomputed": recomputed}
