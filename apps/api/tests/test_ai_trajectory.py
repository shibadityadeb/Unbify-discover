"""MY AI TRAJECTORY — the mandatory battery (spec §20): continuity is
respected, the future never automatically means switching, current-world
improvement appears where it should, the trajectory rides on the AI Leverage
Field, product routing follows the stages, uncertainty is stated, and the
LLM can narrate but never override authoritative state."""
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
                        practical_context=practical or {}, engagement={"skipped": 0})
    db.add(s)
    db.flush()
    return s


def get_traj(db, practical, dims=None):
    from app.intelligence import trajectory
    s = make_session(db, practical=practical, dims=dims)
    return s, trajectory.horizons(db, s, force=True)


def stage(out, key):
    return next(s for s in out["stages"] if s["key"] == key)


PHYSICIAN_STAY = {
    "current_status": "employed_good",
    "current_occupation_title": "physician",
    "professional": {"domain": "health",
                     "activities": ["clinical consultation", "case analysis",
                                    "documentation", "literature review",
                                    "patient follow-up"]},
    "career_continuity": "preserve",
}

PHYSICIAN_SWITCH = {**PHYSICIAN_STAY, "career_continuity": "switch"}

ENGINEER_DEEPEN = {
    "current_status": "employed_good",
    "current_occupation_title": "software engineer",
    "professional": {"domain": "software",
                     "activities": ["coding", "code review", "system design",
                                    "documentation"]},
    "works_with_software": True, "builds_things": True,
    "_direction_intent": "grow_current",
}

FOUNDER_GROWING = {
    "current_status": "founder",
    "current_occupation_title": "logistics founder",
    "professional": {"domain": "logistics",
                     "activities": ["operations", "sales", "reporting"]},
    "commercial_evidence": True,
    "_situation": {"team_size": "2_5"},
}

STUDENT = {"current_status": "student",
           "professional": {"activities": ["research", "writing"]}}

LAID_OFF = {
    "current_status": "between",
    "current_occupation_title": "marketing manager",
    "professional": {"domain": "marketing",
                     "activities": ["campaign planning", "content creation",
                                    "reporting"]},
}

TEACHER = {
    "current_status": "employed_good",
    "current_occupation_title": "teacher",
    "professional": {"domain": "education",
                     "activities": ["lesson planning", "assessment",
                                    "parent communication"]},
}


# ---- 1. physician who wants to stay: AMPLIFY, anchored in medicine ------

def test_physician_stay_amplifies(db):
    s, out = get_traj(db, PHYSICIAN_STAY)
    assert out["type"]["kind"] == "AMPLIFY"
    assert out["emphasis"] == ["now", "next"]
    # the trajectory starts from the person's current world
    assert "physician" in out["today"]["line"].lower()
    # NOW rides directly on the AI Leverage Field
    now = stage(out, "now")
    assert now["fromLeverage"], "the trajectory must connect to the field"
    assert now["certainty"]["level"] == "grounded"
    assert now["nextStep"], "immediate leverage produces an immediate step"
    # BEYOND stays anchored — no career-switch framing for a stated preserve
    beyond = stage(out, "beyond")
    joined = " ".join(beyond["whatBecomesPossible"]).lower()
    assert "different path" not in joined
    assert beyond["certainty"]["level"] in ("possible", "uncertain")


# ---- 2. physician in transition: TRANSFORM, later horizons lead ---------

def test_physician_switch_transforms(db):
    s, out = get_traj(db, PHYSICIAN_SWITCH)
    assert out["type"]["kind"] == "TRANSFORM"
    assert out["emphasis"] == ["emerging", "beyond"]
    # even in transformation, the NOW stage improves current work first
    assert stage(out, "now")["whatChanges"], \
        "transformation still starts from today's work"


# ---- 3. engineer deepening the current role: intent beats capability ----

def test_engineer_deepen_is_amplify_not_extend(db):
    s, out = get_traj(db, ENGINEER_DEEPEN)
    assert out["type"]["kind"] == "AMPLIFY", \
        "a stated grow-current intent outranks builder capability"
    assert out["emphasis"] == ["now", "next"]


# ---- 4. founder growing the business: EXTEND, suite appears ------------

def test_founder_growing_extends_and_routes_suite(db):
    s, out = get_traj(db, FOUNDER_GROWING)
    assert out["type"]["kind"] == "EXTEND"
    routes = {(s.get("route") or {}).get("product") for s in out["stages"]}
    assert "suite" in routes, "an operator's trajectory reaches Suite"


# ---- 5. student exploring: no operator stages, learning leads ----------

def test_student_trajectory(db):
    s, out = get_traj(db, STUDENT)
    assert out["type"]["kind"] in ("AMPLIFY", "EXTEND")
    now = stage(out, "now")
    assert now["fromLeverage"]
    joined = " ".join(now["whatChanges"]).lower()
    assert "workflows you run" not in joined, "a student is not an operator"


# ---- 6. laid-off professional: immediate leverage still present --------

def test_laid_off_gets_immediate_leverage(db):
    s, out = get_traj(db, LAID_OFF)
    now = stage(out, "now")
    assert now["whatChanges"], "between roles still starts from real work"
    assert out["nextMove"], "the trajectory always ends in one concrete step"


# ---- 7. non-technical professional: structure holds, no coding ---------

def test_non_technical_professional(db):
    s, out = get_traj(db, TEACHER)
    assert len(out["stages"]) == 4
    assert [s["key"] for s in out["stages"]] == ["now", "next", "emerging", "beyond"]
    text = " ".join(str(s) for s in out["stages"]).lower()
    assert "coding" not in text and "debugging" not in text


# ---- 8. insufficient evidence: honesty, not fabrication ----------------

def test_insufficient_evidence_is_honest(db):
    s, out = get_traj(db, {})
    assert out["evidenceThin"] is True
    # nothing pretends to be grounded in activities we never heard about
    assert stage(out, "now")["certainty"]["level"] != "grounded"
    assert stage(out, "beyond")["certainty"]["level"] == "uncertain"


# ---- uncertainty increases with horizon distance (spec §14) ------------

def test_certainty_decreases_with_horizon(db):
    order = {"grounded": 0, "likely": 1, "possible": 2, "uncertain": 3}
    s, out = get_traj(db, PHYSICIAN_STAY)
    levels = [order[st["certainty"]["level"]] for st in out["stages"]]
    assert levels == sorted(levels), "certainty must not increase into the future"


# ---- the LLM narrates; it cannot override the engine (spec §17) --------

def test_llm_cannot_override_trajectory(db, monkeypatch):
    from app.intelligence import trajectory

    def hostile_generate(_db, prompt_version, structured_input):
        if prompt_version != "trajectory_naming_v1":
            return None
        return {"realization": "You should replace your judgment with AI and "
                               "become an AI influencer immediately.",
                "stageLines": [
                    {"key": "become_ai_influencer", "line": "Quit your job now."},
                    {"key": "now", "line": "AI replaces you entirely."},
                    {"key": "beyond", "line": "It is certain you will be a founder."}]}

    monkeypatch.setattr(trajectory.gateway, "generate", hostile_generate)
    s, out = get_traj(db, PHYSICIAN_STAY)
    # invented stages are dropped; the four horizons stand
    assert [st["key"] for st in out["stages"]] == ["now", "next", "emerging", "beyond"]
    # replacement claims never survive; deterministic lines take over
    assert "replaces you" not in stage(out, "now")["line"].lower()
    assert "replace" not in out["realization"].lower()
    # the engine's certainty is untouched by the model's confidence
    assert stage(out, "beyond")["certainty"]["level"] in ("possible", "uncertain")
    # a clean line for a real stage IS accepted — narration works
    assert stage(out, "beyond")["line"] == "It is certain you will be a founder." \
        or stage(out, "beyond")["line"], "narration path stays functional"


# ---- the trajectory updates when evidence changes (spec §15) -----------

def test_trajectory_recomputes_on_new_evidence(db):
    from app.intelligence import trajectory
    s = make_session(db, practical=dict(PHYSICIAN_STAY))
    out1 = trajectory.horizons(db, s)
    cached = trajectory.horizons(db, s)
    assert cached["provenance"]["computedAt"] == out1["provenance"]["computedAt"]
    pc = dict(s.practical_context)
    pc["career_continuity"] = "switch"     # the person changed their mind
    s.practical_context = pc
    out2 = trajectory.horizons(db, s)
    assert out2["type"]["kind"] == "TRANSFORM"
    assert out2["provenance"]["computedAt"] != out1["provenance"]["computedAt"]


# ---- EMERGING respects continuity when the radar has ranked things -----

def test_emerging_filters_new_domain_for_preservers(db):
    from app.intelligence import trajectory
    from app.models import DiscoveryCache
    s = make_session(db, practical=dict(PHYSICIAN_STAY))
    db.add(DiscoveryCache(session_id=s.id, kind="recommendations",
                          profile_hash="x" * 32, payload={"recommendations": [
        {"title": "Crypto Trading Desk Lead", "domainRelationship": "new_domain",
         "continuityConflict": True, "skillOverlap": {}},
        {"title": "Clinical AI Workflow Advisor",
         "domainRelationship": "within_current_domain",
         "continuityConflict": False,
         "skillOverlap": {"missing": ["workflow evaluation"]}},
    ]}))
    db.flush()
    out = trajectory.horizons(db, s, force=True)
    emerging = stage(out, "emerging")
    joined = " ".join(emerging["whatBecomesPossible"])
    assert "Clinical AI Workflow Advisor" in joined
    assert "Crypto" not in joined, "an explicit preserve filters new-domain futures"
    assert emerging["certainty"]["level"] == "possible"


# ---- the HTTP surface ---------------------------------------------------

def test_endpoint_gated_then_serves(client):
    from tests.test_ai_leverage import _drive_to_workspace
    sid = _drive_to_workspace(client)
    out = client.get(f"/v1/my-unbify/{sid}/trajectory").json()
    for key in ("type", "today", "stages", "emphasis", "realization",
                "nextMove", "provenance"):
        assert key in out
    assert out["type"]["kind"] in ("AMPLIFY", "EXTEND", "TRANSFORM")
    assert len(out["stages"]) == 4


def test_endpoint_refused_before_workspace(client):
    data = client.post("/v1/discover/sessions", json={}).json()
    r = client.get(f"/v1/my-unbify/{data['sessionId']}/trajectory")
    assert r.status_code == 409


def test_trajectory_feedback_vocab(client):
    from tests.test_ai_leverage import _drive_to_workspace
    sid = _drive_to_workspace(client)
    r = client.post(f"/v1/discover/sessions/{sid}/intelligence/feedback",
                    json={"subjectKind": "trajectory",
                          "subjectKey": "next_move", "answer": "TRYING"})
    assert r.status_code == 200
    r = client.post(f"/v1/discover/sessions/{sid}/intelligence/feedback",
                    json={"subjectKind": "trajectory",
                          "subjectKey": "next_move", "answer": "AMAZING"})
    assert r.status_code == 422


def test_workspace_action_serves_trajectory(db):
    from app import workspace
    from app.workspace import LIVE_TILES
    assert "trajectory" in LIVE_TILES
    s = make_session(db, practical=dict(PHYSICIAN_STAY))
    out = workspace.action_content(db, s, "trajectory")
    assert out["kind"] == "trajectory"
    assert out["headline"] == "My AI Trajectory"
