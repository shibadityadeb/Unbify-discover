"""The My UNBIFY snapshot lifecycle: build in the background, read instantly.

PAGE LOAD = READ. PROFILE CHANGE = BUILD.

The snapshot is a materialized view over the existing intelligence engines
(pipeline, edge, ai_leverage, trajectory, field_intel) — it composes their
latest results, it never re-implements their reasoning. The build runs as a
`workspace_build` job on the existing PostgreSQL queue (world/jobs.py),
drained by the in-process runner within seconds and by the cron worker as
backstop. One deduped job per session coalesces bursts of profile changes;
activation re-checks the source hash so a build from an outdated profile can
never overwrite newer state.
"""
from __future__ import annotations

import hashlib
import json
import time
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from ..models import DiscoverSession, DiscoveryFeedback, IntelligenceJob, \
    ProfileVersion, WorkspaceSnapshot

SNAPSHOT_VERSION = "ws_snapshot_v1"

# the tiles the snapshot prepares, in dependency order: the radar populates
# the recommendations cache the edge reads; the leverage field feeds both the
# trajectory and field intelligence. Order turns today's cold-cache cascades
# into warm hits.
TILE_ORDER = ["opportunities", "edge", "ai_leverage", "trajectory",
              "whats_changing"]
# the two independent branches of that order (§15): the radar chain and the
# leverage chain share only the capability profile, which is pre-warmed
_BRANCHES = [["opportunities", "edge"],
             ["ai_leverage", "trajectory", "whats_changing"]]

# externally-changing market evidence must eventually refresh even with an
# unchanged profile — 6h is the field-intelligence cache TTL, the shortest
# freshness policy already in force (field_intel._CACHE_TTL_HOURS)
STALE_AFTER_HOURS = 6

# the workspace exists from the story's completion onward; earlier states
# have no audience for a prebuilt workspace
BUILD_STATES = ("STORY_COMPLETE", "MATERIALIZATION", "DISCOVER_WORKSPACE")

JOB_TYPE = "workspace_build"

_TILE_LABELS = {
    "edge": "Your UNBIFY Edge",
    "opportunities": "Your AI opportunity radar",
    "ai_leverage": "What AI unlocks for you",
    "trajectory": "My AI Trajectory",
    "whats_changing": "What's changing in your field",
}


# ---------------- source hash: what state produced this snapshot ----------

def source_hash(db: Session, session: DiscoverSession) -> str:
    """Deterministic hash of everything that materially feeds the tiles:
    the capability-extraction input (profile facts, free text, strong dims),
    the routing signals (facts, team, current world, journey state), the
    artifact feedback that reshapes rankings, and the engine versions. An
    unchanged hash means a rebuild would reproduce the same snapshot — so we
    don't run one."""
    from ..content_build import CONTENT_BUILD
    from . import ai_leverage, field_intel, trajectory
    from .. import my_unbify
    from . import profile as profile_svc
    basis = {
        "v": SNAPSHOT_VERSION,
        "build": CONTENT_BUILD,
        "engines": [field_intel.FIELD_INTEL_VERSION, ai_leverage.FIELD_VERSION,
                    trajectory.TRAJECTORY_VERSION],
        "profile": profile_svc.profile_hash(
            profile_svc._extraction_input(db, session)),
        "signals": my_unbify.signals(session),
        "feedback": sorted(
            (f.subject_kind, f.subject_key, f.answer)
            for f in db.query(DiscoveryFeedback)
            .filter_by(session_id=session.id).all()),
    }
    return hashlib.sha256(
        json.dumps(basis, sort_keys=True, default=str).encode()).hexdigest()[:40]


# ---------------- read path ----------------

def latest(db: Session, session_id: str) -> WorkspaceSnapshot | None:
    """The page-open query: newest servable snapshot (§41)."""
    return (db.query(WorkspaceSnapshot)
            .filter(WorkspaceSnapshot.session_id == session_id,
                    WorkspaceSnapshot.status.in_(("ready", "stale")))
            .order_by(WorkspaceSnapshot.version.desc()).first())


def _freshness(db: Session, session: DiscoverSession,
               snap: WorkspaceSnapshot) -> bool:
    """Stale-while-revalidate (§8): a hash mismatch or an aged build marks
    the snapshot stale and queues a refresh — but never blocks the read."""
    aged = (datetime.utcnow() - (snap.built_at or snap.created_at)
            > timedelta(hours=STALE_AFTER_HOURS))
    fresh = (not aged and snap.snapshot_version == SNAPSHOT_VERSION
             and snap.source_hash == source_hash(db, session))
    if not fresh:
        if snap.status == "ready":
            snap.status = "stale"
            db.flush()
        request_build(db, session, reason="stale_read")
    return fresh


def serve_tile(db: Session, session: DiscoverSession, action_id: str) -> dict | None:
    """Return the prepared payload for one tile, or None when no snapshot
    holds it yet (the caller shells + queues). Reading a stale snapshot
    serves it immediately and refreshes in the background."""
    snap = latest(db, session.id)
    if snap is None:
        return None
    payload = (snap.sections or {}).get(action_id)
    if payload is None:
        # snapshot exists but this section never landed — treat as stale so
        # the refresh can fill it, and let the caller shell this open
        request_build(db, session, reason="section_missing")
        return None
    fresh = _freshness(db, session, snap)
    section_ready = (snap.section_status or {}).get(action_id) == "ready"
    return {**payload, "snapshot": {
        "status": "ready" if (fresh and section_ready) else "stale",
        "updatedAt": (snap.built_at or snap.created_at).isoformat(),
    }}


def snapshot_state(db: Session, session: DiscoverSession,
                   include_data: bool = False) -> dict:
    """Status block for the workspace payload and GET /v1/my-unbify — and
    the return-visit checkpoint: a missing or stale snapshot queues its
    build here (§28), so this read is also the prebuild trigger."""
    snap = latest(db, session.id)
    if snap is None:
        job = request_build(db, session, reason="missing")
        out = {"status": "building" if job is not None else "unavailable",
               "updatedAt": None, "sections": {}}
        if include_data:
            out["data"] = {}
        return out
    fresh = _freshness(db, session, snap)
    out = {"status": "ready" if fresh else "stale",
           "updatedAt": (snap.built_at or snap.created_at).isoformat(),
           "sections": dict(snap.section_status or {})}
    if include_data:
        out["data"] = dict(snap.sections or {})
    return out


def building_shell(action_id: str) -> dict:
    """What a tile open returns before the first snapshot ever lands: an
    honest shell the frontend renders as a shaped skeleton and polls — never
    a request that waits on the full intelligence pipeline."""
    return {"kind": "building",
            "headline": _TILE_LABELS.get(action_id, "Preparing"),
            "supportingText": "Your space is being prepared from your "
                              "Discover evidence.",
            "action": action_id,
            "snapshot": {"status": "building", "updatedAt": None}}


# ---------------- enqueue (the only write the request path does) ----------

def request_build(db: Session, session: DiscoverSession, reason: str = "",
                  force: bool = False) -> IntelligenceJob | None:
    """Queue one background build for this session. The dedupe key is the
    session alone, so any burst of profile changes coalesces into a single
    pending job (§11/§13) that reads the LATEST state when it runs; a change
    landing mid-build is caught by the activation hash check and re-queued.
    `force` rebuilds even on an unchanged source hash — for evidence that
    lives outside the hash, like a fresh market sweep. A no-op before the
    story completes."""
    if session.journey_status not in BUILD_STATES:
        return None
    from ..world import jobs
    job = jobs.enqueue(db, JOB_TYPE,
                       scope={"sessionId": session.id, "reason": reason,
                              "force": force},
                       scope_hash=f"wsb:{session.id}", priority=50)
    if force and not (job.scope or {}).get("force"):
        # deduped onto an already-pending job: the force intent must survive
        job.scope = {**(job.scope or {}), "force": True}
        db.flush()
    from . import sweep_runner
    sweep_runner.kick()
    return job


# ---------------- the background build ----------------

def _build_sections(session_id: str, tiles: list[str],
                    sections: dict, section_status: dict,
                    durations: dict, failures: dict) -> None:
    """Build one branch of tiles on its own session (thread-safe: the shared
    job session is never touched off-thread — same discipline as the
    pipeline's concurrent explanations)."""
    from ..db import SessionLocal
    from .. import workspace
    s = SessionLocal()
    try:
        sess = s.get(DiscoverSession, session_id)
        for tile in tiles:
            t0 = time.perf_counter()
            try:
                sections[tile] = workspace.build_tile(s, sess, tile)
                section_status[tile] = "ready"
                s.commit()
            except Exception as e:   # one broken engine must not blank the page
                s.rollback()
                failures[tile] = str(e)[:300]
            durations[tile] = int((time.perf_counter() - t0) * 1000)
    finally:
        s.close()


def run_workspace_build(db: Session, job: IntelligenceJob) -> dict:
    """Job handler: assemble the complete My UNBIFY snapshot from the
    existing engines, then activate it atomically. Skips when the current
    snapshot already matches the source state — five page opens cause zero
    rebuilds (§7)."""
    from .. import workspace
    from . import profile as profile_svc
    from ..llm import gateway

    scope = job.scope or {}
    session = db.get(DiscoverSession, scope.get("sessionId") or "")
    if session is None:
        return {"skipped": "no session"}
    if session.journey_status not in BUILD_STATES:
        return {"skipped": f"state {session.journey_status}"}

    target_hash = source_hash(db, session)
    current = latest(db, session.id)
    if not scope.get("force") and current is not None \
            and current.snapshot_version == SNAPSHOT_VERSION \
            and current.source_hash == target_hash \
            and (datetime.utcnow() - (current.built_at or current.created_at)
                 <= timedelta(hours=STALE_AFTER_HOURS)):
        # same source state, young build → rebuilding would reproduce it.
        # The age guard matters: market evidence is outside the source hash,
        # so an AGED snapshot must rebuild even on a hash match — otherwise
        # a stale read would re-enqueue forever against a build that always
        # skips.
        if current.status == "stale":
            current.status = "ready"
            db.flush()
        return {"skipped": "fresh", "snapshotId": current.id}

    from sqlalchemy import func
    profile_version_id = (
        db.query(ProfileVersion.id).filter_by(session_id=session.id)
        .order_by(ProfileVersion.created_at.desc()).limit(1).scalar())
    # version over ALL rows (superseded/failed included) so numbers never
    # collide and `latest` ordering stays total
    next_version = (db.query(func.max(WorkspaceSnapshot.version))
                    .filter_by(session_id=session.id).scalar() or 0) + 1
    snap = WorkspaceSnapshot(
        session_id=session.id, status="building",
        version=next_version,
        snapshot_version=SNAPSHOT_VERSION, source_hash=target_hash,
        profile_version_id=profile_version_id,
        build_meta={"reason": scope.get("reason") or "", "jobId": job.id})
    db.add(snap)
    # committed before any engine runs: a per-tile rollback must roll back
    # that tile's partial writes, never the snapshot row itself
    db.commit()

    t_start = time.perf_counter()
    # one capability extraction (one LLM call at most) that every engine
    # then reuses via its cache — the branches never race into duplicates
    try:
        profile_svc.extract(db, session)
        db.commit()
    except Exception:
        db.rollback()

    sections: dict = {}
    section_status: dict = {}
    durations: dict = {}
    failures: dict = {}
    if gateway.available():
        # the two branches are independent (§15) — run them concurrently,
        # each on its own session, like the pipeline's explanation fan-out
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=len(_BRANCHES)) as ex:
            list(ex.map(
                lambda tiles: _build_sections(session.id, tiles, sections,
                                              section_status, durations,
                                              failures),
                _BRANCHES))
        session = db.get(DiscoverSession, session.id)
    else:
        # deterministic path (tests, LLM outage): same build, in order —
        # the structured fallbacks keep every section available (§33)
        for tile in TILE_ORDER:
            t0 = time.perf_counter()
            try:
                sections[tile] = workspace.build_tile(db, session, tile)
                section_status[tile] = "ready"
                db.commit()
            except Exception as e:
                db.rollback()
                failures[tile] = str(e)[:300]
            durations[tile] = int((time.perf_counter() - t0) * 1000)
        session = db.get(DiscoverSession, session.id)
        snap = db.get(WorkspaceSnapshot, snap.id)

    # a failed section keeps its previous result rather than vanishing (§35)
    prev_sections = dict(current.sections or {}) if current is not None else {}
    for tile in TILE_ORDER:
        if tile in sections:
            continue
        if tile in prev_sections:
            sections[tile] = prev_sections[tile]
            section_status[tile] = "stale"
        else:
            section_status[tile] = "unavailable"

    snap.sections = sections
    snap.section_status = section_status
    snap.build_meta = {**snap.build_meta, "durations": durations,
                       "failures": failures,
                       "totalMs": int((time.perf_counter() - t_start) * 1000)}

    # nothing built fresh → the build failed. It must not activate (a copy
    # of old content re-stamped "ready" would lie about freshness); the
    # previous READY/STALE snapshot stays active untouched (§32) and keeps
    # serving stale-while-revalidate until a build succeeds.
    if not any(section_status.get(t) == "ready" for t in TILE_ORDER):
        snap.status = "failed"
        snap.error = json.dumps(failures)[:2000]
        db.commit()   # the failed row must survive the job-level rollback
        raise RuntimeError(f"workspace build produced no sections: {failures}")

    # activation guard (§37): the profile may have moved while we built —
    # a snapshot of outdated state must never overwrite newer state
    db.expire(session)
    session = db.get(DiscoverSession, session.id)
    now_hash = source_hash(db, session)
    if now_hash != target_hash:
        snap.status = "superseded"
        db.flush()
        request_build(db, session, reason="superseded_mid_build")
        return {"superseded": True, "snapshotId": snap.id}

    # atomic activation (§36): the new row becomes READY and every older
    # servable row retires in the same transaction
    (db.query(WorkspaceSnapshot)
     .filter(WorkspaceSnapshot.session_id == session.id,
             WorkspaceSnapshot.status.in_(("ready", "stale")),
             WorkspaceSnapshot.version < snap.version)
     .update({"status": "superseded"}, synchronize_session="fetch"))
    snap.status = "ready"
    snap.built_at = datetime.utcnow()
    db.flush()
    from ..events import emit
    emit(db, session.id, "workspace.snapshot_built",
         {"snapshotId": snap.id, "version": snap.version,
          "sections": section_status,
          "totalMs": snap.build_meta.get("totalMs")})
    return {"snapshotId": snap.id, "version": snap.version,
            "sections": section_status, "durations": durations}
