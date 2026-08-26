"""The generation engine behind the retired transfer tile: the batching that
made it fast must not change what generation returns (the sweep still powers
explore.possibilities and direction tests). The tile itself was replaced by
the AI Leverage Field — see test_ai_leverage.py."""
import pytest


@pytest.fixture()
def db(client):
    from app.db import SessionLocal
    s = SessionLocal()
    yield s
    s.rollback()
    s.close()


def make_session(db, practical=None):
    from app.models import AnonymousIdentity, DiscoverSession
    anon = AnonymousIdentity()
    db.add(anon)
    db.flush()
    s = DiscoverSession(anon_id=anon.id, journey_status="DISCOVER_WORKSPACE",
                        dimensions={}, counters={},
                        practical_context=practical or {}, engagement={"skipped": 0})
    db.add(s)
    db.flush()
    return s


def test_transfer_tile_retired_for_ai_leverage():
    from app.workspace import LIVE_TILES
    assert "transfer" not in LIVE_TILES
    assert "ai_leverage" in LIVE_TILES


def test_retired_transfer_action_answers_honestly(db):
    from app import workspace
    s = make_session(db, practical={
        "current_occupation_title": "software engineer",
        "professional": {"domain": "software"},
        "works_with_software": True, "builds_things": True})
    out = workspace.action_content(db, s, "transfer")
    assert out["kind"] == "single"


def test_signals_bulk_matches_signal_for(db):
    """The batch must return exactly what the per-row lookups returned,
    geography fallback included."""
    from app.models import WIOccupation
    from app.world import signals
    occs = db.query(WIOccupation).filter_by(status="active").all()
    bulk = signals.signals_bulk(
        db, ("demand_direction", "self_employment_prevalence"), "*")
    for occ in occs:
        for construct in ("demand_direction", "self_employment_prevalence"):
            single = signals.signal_for(db, occ.id, construct, "*")
            got = bulk.get((occ.id, construct))
            assert (single is None) == (got is None)
            if single is not None:
                assert got.id == single.id


def test_recommend_accepts_precomputed_generation(db):
    from app.world import matching
    s = make_session(db, practical={
        "current_occupation_title": "software engineer",
        "professional": {"domain": "software"},
        "works_with_software": True, "builds_things": True})
    gen = matching.generate_candidates(db, s)
    assert gen["status"] == "ok"
    rec = matching.recommend(db, s, gen=gen)
    assert rec is not None


def test_retired_explore_action_answers_honestly(db):
    """The catalog-backed Opportunity Map is retired: its three canned
    archetypes ignored the person's actual profession. An old client asking
    for it gets the honest not-ready shape, not a crash."""
    from app import workspace
    s = make_session(db, practical={
        "current_occupation_title": "software engineer",
        "professional": {"domain": "software"},
        "works_with_software": True, "builds_things": True})
    out = workspace.action_content(db, s, "explore")
    assert out["kind"] == "single"
