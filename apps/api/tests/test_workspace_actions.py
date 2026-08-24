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


def test_launch_scope_only_explore_is_live():
    """Launch state: the Opportunity Map is the one live tile; every other
    action ships visible but explicitly Coming soon, sorted after it —
    an honest label instead of a tile that errors when tapped."""
    from app.workspace import LIVE_TILES, rank_actions

    class _DB:                       # rank_actions only queries MaterialObject
        def query(self, *a):
            class _Q:
                def filter_by(self, **kw): return self
                def all(self): return []
            return _Q()

    s = _session("employed_good")
    ranked = rank_actions(_DB(), s, available_actions(s))
    assert LIVE_TILES == {"explore"}
    live = [a for a in ranked if not a["comingSoon"]]
    assert [a["id"] for a in live] == ["explore"]
    assert ranked[0]["id"] == "explore", "the live tile leads the list"
    for a in ranked[1:]:
        assert a["comingSoon"] is True
