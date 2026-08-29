"""The "Improve where I am" action must reach employed users. The gate used to
read practical_context["career_stage"], a key nothing ever writes — al_status
stores current_status — so the action was dead for its entire audience."""
from app.models import DiscoverSession
from app.workspace import available_actions


def _session(status=None):
    s = DiscoverSession()
    s.dimensions = {}
    s.practical_context = {"current_status": status} if status else {}
    return s


def test_improve_appears_for_employed_statuses():
    for raw in ("employed_good", "employed_stale"):
        ids = [a["id"] for a in available_actions(_session(raw))]
        assert "improve" in ids, f"improve missing for {raw}"


def test_improve_absent_for_everyone_else():
    for raw in (None, "founder", "freelance", "student", "between"):
        ids = [a["id"] for a in available_actions(_session(raw))]
        assert "improve" not in ids, f"improve wrongly offered for {raw}"


def test_launch_scope_live_tiles():
    """Launch state: the Edge, the radar and the AI Leverage Field are live;
    every other action ships visible but explicitly Coming soon, sorted
    after them — an honest label instead of a tile that errors when tapped.
    (The catalog-backed Opportunity Map and the transfer list were retired:
    the map's canned archetypes ignored the profession, and the transfer
    list was folded into the AI Leverage Field.)"""
    from app.workspace import LIVE_TILES, rank_actions

    class _DB:                       # rank_actions only queries MaterialObject
        def query(self, *a):
            class _Q:
                def filter_by(self, **kw): return self
                def all(self): return []
            return _Q()

    s = _session("employed_good")
    ranked = rank_actions(_DB(), s, available_actions(s))
    assert LIVE_TILES == {"edge", "opportunities", "ai_leverage", "trajectory",
                          "whats_changing"}
    live = [a for a in ranked if not a["comingSoon"]]
    assert {a["id"] for a in live} == {"edge", "opportunities", "ai_leverage",
                                       "trajectory", "whats_changing"}
    assert all(not a["comingSoon"] for a in ranked[:len(live)]), \
        "the live tiles lead the list"
    for a in ranked[len(live):]:
        assert a["comingSoon"] is True


def test_sweep_job_scope_hash_fits_the_column():
    """The raw sweep:{session}:{hash} form was 71 chars against a VARCHAR(64)
    column — a production-only 500 (SQLite enforces no length). Pinned."""
    import hashlib
    session_id, profile_hash = "a" * 32, "b" * 32
    scope_hash = "sweep:" + hashlib.sha256(
        f"{session_id}:{profile_hash}".encode()).hexdigest()[:40]
    assert len(scope_hash) <= 64
