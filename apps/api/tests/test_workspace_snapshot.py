"""MY UNBIFY SNAPSHOT — the mandatory battery (performance spec §45):
page load is a READ, profile change is a BUILD. First open shells and queues
exactly one job; a ready snapshot serves with no engine work; repeat visits
cause zero rebuilds; profile changes invalidate and queue; bursts coalesce;
stale serves immediately; failed builds keep the previous snapshot; a build
of outdated state can never overwrite newer state; the structured workspace
survives LLM/Apify outage; and the engines share prepared state."""
import pytest


@pytest.fixture()
def db(client):
    from app.db import SessionLocal
    s = SessionLocal()
    yield s
    s.rollback()
    s.close()


def make_session(db, practical=None, dims=None, status="DISCOVER_WORKSPACE"):
    from app.models import AnonymousIdentity, DiscoverSession
    anon = AnonymousIdentity()
    db.add(anon)
    db.flush()
    s = DiscoverSession(anon_id=anon.id, journey_status=status,
                        dimensions=dims or {}, counters={},
                        practical_context=practical or {},
                        engagement={"skipped": 0})
    db.add(s)
    db.flush()
    return s


OPERATOR = {
    "current_status": "practice_owner", "runs_own_practice": True,
    "practice_kind": "consultancy",
    "current_occupation_title": "operations consultant",
    "professional": {"domain": "logistics",
                     "activities": ["process design", "client reporting",
                                    "vendor negotiation"]},
}


def _jobs(db, session_id=None):
    from app.models import IntelligenceJob
    q = db.query(IntelligenceJob).filter_by(job_type="workspace_build")
    rows = q.all()
    if session_id is not None:
        rows = [j for j in rows if (j.scope or {}).get("sessionId") == session_id]
    return rows


def _drain(db):
    # loop: the shared queue may hold builds from earlier tests' sessions,
    # and one drain pass caps at MAX_JOBS_PER_DRAIN
    from app.world import worker
    while True:
        out = worker.drain(db)
        db.commit()
        if not out.get("completed") and not out.get("failed"):
            break


def _built_session(db, practical=None):
    """A workspace session with its snapshot already built — the normal
    state of the world when a real user opens My UNBIFY."""
    from app.intelligence import workspace_snapshot as ws_snap
    s = make_session(db, practical=practical or dict(OPERATOR))
    ws_snap.request_build(db, s, reason="test_seed")
    db.commit()
    _drain(db)
    db.expire_all()
    return s


# ---------------- Test 1: first build ----------------

def test_first_open_shells_and_queues_exactly_one_job(client, db):
    s = make_session(db, practical=dict(OPERATOR))
    db.commit()
    r = client.get(f"/v1/my-unbify/{s.id}").json()
    assert r["status"] == "building"
    assert _jobs(db, s.id) and len(_jobs(db, s.id)) == 1
    # a tile open before the build lands is an honest shell, not a wait
    t = client.get(f"/v1/workspace/{s.id}/actions/opportunities").json()
    assert t["kind"] == "building"
    assert t["snapshot"]["status"] == "building"
    assert t["headline"]
    # repeated opens do not stack jobs (dedupe)
    client.get(f"/v1/my-unbify/{s.id}")
    client.get(f"/v1/workspace/{s.id}/actions/edge")
    assert len(_jobs(db, s.id)) == 1


# ---------------- Test 2: ready snapshot, no engine work ----------------

def test_ready_snapshot_serves_without_touching_engines(client, db, monkeypatch):
    s = _built_session(db)
    from app.models import WorkspaceSnapshot
    snap = (db.query(WorkspaceSnapshot).filter_by(session_id=s.id,
                                                  status="ready").one())
    assert snap.sections.get("opportunities", {}).get("kind") == "intelligence"

    # the read path must not generate: every engine entry point is a tripwire
    def _boom(*a, **k):
        raise AssertionError("engine invoked on the read path")
    import app.intelligence.pipeline as pipeline
    import app.intelligence.edge as edge
    import app.intelligence.ai_leverage as ai_leverage
    import app.intelligence.trajectory as trajectory
    import app.intelligence.field_intel as field_intel
    import app.llm.gateway as gateway
    monkeypatch.setattr(pipeline, "run", _boom)
    monkeypatch.setattr(edge, "derive", _boom)
    monkeypatch.setattr(ai_leverage, "field", _boom)
    monkeypatch.setattr(trajectory, "horizons", _boom)
    monkeypatch.setattr(field_intel, "brief", _boom)
    monkeypatch.setattr(gateway, "generate", _boom)

    r = client.get(f"/v1/my-unbify/{s.id}").json()
    assert r["status"] == "ready"
    assert set(r["sections"]) == {"opportunities", "edge", "ai_leverage",
                                  "trajectory", "whats_changing"}
    for tile, kind in (("opportunities", "intelligence"), ("edge", "edge"),
                       ("ai_leverage", "ai_leverage"),
                       ("trajectory", "trajectory"),
                       ("whats_changing", "field_intel")):
        t = client.get(f"/v1/workspace/{s.id}/actions/{tile}").json()
        assert t["kind"] == kind, tile
        assert t["snapshot"]["status"] == "ready"


# ---------------- Test 3: repeated visits, zero rebuilds ----------------

def test_twenty_opens_cause_zero_additional_builds(client, db):
    s = _built_session(db)
    before = len(_jobs(db, s.id))
    for _ in range(20):
        r = client.get(f"/v1/my-unbify/{s.id}").json()
        assert r["status"] == "ready"
        client.get(f"/v1/workspace/{s.id}/actions/opportunities")
    db.expire_all()
    assert len(_jobs(db, s.id)) == before


# ---------------- Tests 4 & 6: profile change → stale-while-revalidate ----

def test_profile_change_invalidates_and_queues_but_never_blocks(client, db):
    s = _built_session(db)
    before = len(_jobs(db, s.id))
    pc = dict(s.practical_context)
    pc["builds_things"] = True   # a material fact (extraction-input key)
    s.practical_context = pc
    db.commit()
    r = client.get(f"/v1/my-unbify/{s.id}").json()
    # the old snapshot serves immediately — with its data — while the
    # refresh happens in the background
    assert r["status"] == "stale"
    assert r["data"]["opportunities"]["kind"] == "intelligence"
    db.expire_all()
    pending = [j for j in _jobs(db, s.id) if j.status == "pending"]
    assert len(_jobs(db, s.id)) == before + 1 and len(pending) == 1
    # tile reads serve the stale content too, marked honestly
    t = client.get(f"/v1/workspace/{s.id}/actions/edge").json()
    assert t["kind"] == "edge" and t["snapshot"]["status"] == "stale"
    # the queued refresh converges back to ready
    _drain(db)
    db.expire_all()
    assert client.get(f"/v1/my-unbify/{s.id}").json()["status"] == "ready"


# ---------------- Test 5: debounce ----------------

def test_burst_of_changes_coalesces_into_one_build(client, db):
    s = _built_session(db)
    before = len(_jobs(db, s.id))
    for i in range(3):
        pc = dict(s.practical_context)
        pc[["freelance_experience", "commercial_evidence",
            "client_exposure"][i]] = True
        s.practical_context = pc
        db.commit()
        client.get(f"/v1/my-unbify/{s.id}")
    db.expire_all()
    assert len(_jobs(db, s.id)) == before + 1


# ---------------- Test 7: failed rebuild keeps the last snapshot ----------

def test_failed_build_never_destroys_previous_snapshot(client, db, monkeypatch):
    s = _built_session(db)
    pc = dict(s.practical_context)
    pc["independent_projects"] = True
    s.practical_context = pc
    db.commit()
    client.get(f"/v1/my-unbify/{s.id}")   # marks stale + queues refresh

    import app.workspace as workspace
    def _broken(db_, sess, tile):
        raise RuntimeError("engine down")
    monkeypatch.setattr(workspace, "build_tile", _broken)
    _drain(db)
    db.expire_all()

    # previous content still serves, honestly marked stale; failure recorded
    r = client.get(f"/v1/my-unbify/{s.id}").json()
    assert r["status"] == "stale"
    assert r["data"]["opportunities"]["kind"] == "intelligence"
    failed = [j for j in _jobs(db, s.id) if j.status == "failed"]
    assert failed and failed[-1].last_error


# ---------------- Test 8: concurrent build, single activation -------------

def test_second_identical_build_skips_instead_of_double_activating(client, db):
    from app.intelligence import workspace_snapshot as ws_snap
    from app.models import IntelligenceJob, WorkspaceSnapshot
    s = _built_session(db)
    job = IntelligenceJob(job_type="workspace_build",
                          scope={"sessionId": s.id, "reason": "dup"})
    db.add(job)
    db.commit()
    out = ws_snap.run_workspace_build(db, job)
    db.commit()
    assert out.get("skipped") == "fresh"
    ready = (db.query(WorkspaceSnapshot)
             .filter_by(session_id=s.id, status="ready").all())
    assert len(ready) == 1


# ---------------- Test 9: stale build cannot overwrite newer state --------

def test_build_of_outdated_state_is_superseded_not_activated(client, db, monkeypatch):
    from app.intelligence import workspace_snapshot as ws_snap
    from app.models import IntelligenceJob, WorkspaceSnapshot
    s = _built_session(db)
    ready_before = (db.query(WorkspaceSnapshot)
                    .filter_by(session_id=s.id, status="ready").one())
    pc = dict(s.practical_context)
    pc["practice_kind"] = "v10 studio"
    s.practical_context = pc
    db.commit()

    import app.workspace as workspace
    real_build_tile = workspace.build_tile

    def _mutating(db_, sess, tile):
        if tile == "whats_changing":     # the profile moves mid-build —
            # written before this tile's own writes so SQLite's single-writer
            # lock is free (in Postgres the two transactions just interleave)
            from app.db import SessionLocal
            with SessionLocal() as other:
                from app.models import DiscoverSession
                row = other.get(DiscoverSession, sess.id)
                pc2 = dict(row.practical_context)
                pc2["practice_kind"] = "v11 collective"
                row.practical_context = pc2
                other.commit()
        return real_build_tile(db_, sess, tile)
    monkeypatch.setattr(workspace, "build_tile", _mutating)

    job = IntelligenceJob(job_type="workspace_build",
                          scope={"sessionId": s.id, "reason": "race"})
    db.add(job)
    db.commit()
    out = ws_snap.run_workspace_build(db, job)
    db.commit()
    db.expire_all()
    assert out.get("superseded") is True
    # the outdated build never became servable; a fresh build was queued
    superseded = (db.query(WorkspaceSnapshot)
                  .filter_by(id=out["snapshotId"]).one())
    assert superseded.status == "superseded"
    servable = [r for r in db.query(WorkspaceSnapshot).filter_by(session_id=s.id)
                if r.status in ("ready", "stale")]
    assert [r.id for r in servable] == [ready_before.id]
    assert any(j.status == "pending" for j in _jobs(db, s.id))


# ---------------- Tests 10 & 11: LLM / Apify unavailable ------------------

def test_structured_workspace_survives_llm_and_apify_outage(client, db):
    # the test environment IS the outage: gateway.available() and
    # market.live_available() are both False — the build must still produce
    # every section from structured, deterministic content
    from app.llm import gateway
    from app.intelligence import market
    assert not gateway.available()
    assert market.live_available(db)[0] is False
    s = _built_session(db)
    r = client.get(f"/v1/my-unbify/{s.id}").json()
    assert r["status"] == "ready"
    assert all(v == "ready" for v in r["sections"].values())
    recs = r["data"]["opportunities"].get("recommendations")
    assert isinstance(recs, list)
    assert r["data"]["ai_leverage"].get("kind") == "ai_leverage"


# ---------------- Test 12: cross-feature reuse ----------------------------

def test_engines_share_prepared_profile_state(client, db):
    from app.models import DiscoveryCache
    s = _built_session(db)
    profiles = (db.query(DiscoveryCache)
                .filter_by(session_id=s.id, kind="profile").all())
    # six engines consumed the capability profile; it was extracted once
    assert len(profiles) == 1
    leverage = (db.query(DiscoveryCache)
                .filter_by(session_id=s.id, kind="ai_leverage").all())
    # trajectory and field intelligence reused the leverage field
    assert len(leverage) == 1


# ---------------- aged snapshot: TTL refresh actually rebuilds ------------

def test_aged_snapshot_rebuilds_despite_unchanged_hash(client, db):
    # market evidence lives outside the source hash, so an aged snapshot
    # must rebuild on a hash match — a skip here would stale-churn forever
    from datetime import datetime, timedelta
    from app.models import WorkspaceSnapshot
    s = _built_session(db)
    snap = (db.query(WorkspaceSnapshot)
            .filter_by(session_id=s.id, status="ready").one())
    old_id = snap.id
    snap.built_at = datetime.utcnow() - timedelta(hours=48)
    db.commit()
    r = client.get(f"/v1/my-unbify/{s.id}").json()
    assert r["status"] == "stale"          # served immediately, refresh queued
    _drain(db)
    db.expire_all()
    fresh = (db.query(WorkspaceSnapshot)
             .filter_by(session_id=s.id, status="ready").one())
    assert fresh.id != old_id              # a real rebuild, not a skip
    assert client.get(f"/v1/my-unbify/{s.id}").json()["status"] == "ready"


# ---------------- workspace summary carries the snapshot state ------------

def test_workspace_summary_reports_snapshot_status(client, db):
    s = _built_session(db)
    from app.workspace import workspace_summary
    out = workspace_summary(db, s)
    assert out["snapshot"]["status"] in ("ready", "stale")
    assert out["snapshot"]["updatedAt"]
