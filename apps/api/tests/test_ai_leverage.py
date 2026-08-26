"""AI LEVERAGE FIELD — the mandatory battery from the spec (§36-§37):
profession-agnostic structure, task-level reasoning, the human-judgment
guardrail, solo/team/builder implementation modes, need-first product
routing, feedback as evidence, and the LLM boundary (language, never claims).
"""
import pytest


@pytest.fixture()
def db(client):
    from app.db import SessionLocal
    s = SessionLocal()
    yield s
    s.rollback()
    s.close()


def dim(est, conf, n=4):
    return {"estimate": est, "confidence": conf, "variance": 0.1,
            "evidence_count": n, "pos_w": max(0.0, est * 2), "neg_w": max(0.0, -est * 2)}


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


def get_field(db, practical, dims=None, force=True):
    from app.intelligence import ai_leverage
    s = make_session(db, practical=practical, dims=dims)
    return s, ai_leverage.field(db, s, force=force)


def all_moves(out):
    return [m for tier in ("now", "next", "beyond") for m in out[tier]]


EMPLOYED_PHYSICIAN = {
    "current_status": "employed_good",
    "current_occupation_title": "physician",
    "professional": {"domain": "health",
                     "activities": ["clinical consultation", "case analysis",
                                    "documentation", "literature review",
                                    "patient follow-up"]},
    "career_continuity": "preserve",
}

SOLO_ARCHITECT = {
    "current_status": "practice_owner", "runs_own_practice": True,
    "practice_kind": "studio",
    "current_occupation_title": "architect",
    "professional": {"domain": "architecture",
                     "activities": ["design", "client communication",
                                    "documentation", "site coordination"]},
    "_situation": {"team_size": "just_me"},
}

TEAM_OPERATOR = {
    "current_status": "founder",
    "current_occupation_title": "logistics company founder",
    "professional": {"domain": "logistics",
                     "activities": ["operations", "dispatch scheduling",
                                    "customer support", "reporting"]},
    "_situation": {"team_size": "6_20"},
    "_routing": {"knowledge_complexity": "yes"},
    "commercial_evidence": True,
}

BUILDER = {
    "current_status": "freelance", "builds_things": True,
    "works_with_software": True, "commercial_evidence": True,
    "current_occupation_title": "consultant",
    "professional": {"domain": "operations",
                     "activities": ["process analysis", "reporting",
                                    "client communication"]},
    "_routing": {"builder_intent": "yes"},
}


# ---- Test 1: employed professional — improve the current job, never a
#      career switch invented from nowhere ----

def test_employed_professional_improves_current_work(db):
    s, out = get_field(db, EMPLOYED_PHYSICIAN)
    moves = all_moves(out)
    assert moves, "an employed professional with stated activities gets a field"
    # task-level: moves anchor to the person's OWN activities or to explicit
    # person-level shapes — never to an unrelated occupation
    stated = {a for a in EMPLOYED_PHYSICIAN["professional"]["activities"]}
    task_moves = [m for m in moves if m["activity"] in stated]
    assert task_moves, "moves reason at the person's task level"
    # continuity preserve: nothing frames leaving the profession
    for m in moves:
        assert "career" != (m.get("route") or {}).get("product") or \
            m["shape"] == "LEARN", "career routes only through skill growth"
    assert out["situation"] == "employed"
    assert out["provenance"]["continuity"] == "preserve_current_profession"


# ---- Test 7 + 8 territory: high-stakes tasks keep the human primary ----

def test_judgment_tasks_are_never_automated(db):
    s, out = get_field(db, EMPLOYED_PHYSICIAN)
    for m in all_moves(out):
        if m["category"] in ("decision", "interaction"):
            assert m["humanPrimary"] is True
            assert m["shape"] != "AUTOMATE", \
                f"judgment work {m['activity']} must not be automated"
    # consultation (interaction) and case analysis (decision) both present
    cats = {m["category"] for m in all_moves(out)}
    assert "interaction" in cats or "decision" in cats


# ---- Test 2: solo operator — solo implementation surfaces ----

def test_solo_operator_gets_solo_moves(db):
    s, out = get_field(db, SOLO_ARCHITECT)
    moves = all_moves(out)
    assert any(m["mode"] in ("SOLO", "ASSISTED") for m in out["now"]), \
        "a solo operator gets things to try themselves"
    assert out["situation"] == "operator"
    # the operator systemize move exists and routes to suite need-first
    op = [m for m in moves if m["shape"] == "OPERATE"]
    assert op and (op[0].get("route") or {}).get("product") == "suite"
    assert "worth systemizing" in op[0]["route"]["need"].lower()


# ---- Test 3 + 5: team operator — team/system moves, Brain becomes real ----

def test_team_operator_routes_team_and_brain(db):
    s, out = get_field(db, TEAM_OPERATOR)
    moves = all_moves(out)
    routes = {(m.get("route") or {}).get("product") for m in moves}
    assert "suite" in routes, "an operator's systemize path routes to Suite"
    discover_moves = [m for m in moves if m["shape"] == "DISCOVER"]
    if discover_moves:
        assert any((m.get("route") or {}).get("product") == "brain"
                   for m in discover_moves), \
            "team + stated knowledge complexity makes Brain relevant"


# ---- Test 4 + 10: builder — build/monetize routes to Marketplace ----

def test_builder_routes_marketplace(db):
    s, out = get_field(db, BUILDER)
    moves = all_moves(out)
    monetize = [m for m in moves if m["shape"] in ("MONETIZE", "BUILD")]
    assert monetize, "a builder with commercial evidence gets build/earn moves"
    assert any((m.get("route") or {}).get("product") == "marketplace_build"
               for m in monetize)


def test_builder_required_routes_marketplace_need(db):
    # an operator with a stated build need and NO technical capability:
    # the high-complexity build move needs a builder
    practical = {
        "current_status": "practice_owner", "runs_own_practice": True,
        "practice_kind": "clinic",
        "current_occupation_title": "physician",
        "professional": {"domain": "health",
                         "activities": ["patient follow-up", "documentation"]},
        "_routing": {"build_need": "yes"},
    }
    s, out = get_field(db, practical)
    build = [m for m in all_moves(out) if m["shape"] == "BUILD"]
    assert build
    assert build[0]["mode"] == "BUILDER_REQUIRED"
    assert (build[0].get("route") or {}).get("product") == "marketplace_need"


# ---- Test 6: explicit switch intent lets AI support the transition ----

def test_transition_mode_for_between_roles(db):
    practical = {
        "current_status": "between",
        "current_occupation_title": "teacher",
        "professional": {"domain": "education",
                         "activities": ["lesson planning", "assessment"]},
    }
    s, out = get_field(db, practical)
    assert out["situation"] == "transition"
    learn = [m for m in all_moves(out) if m["shape"] == "LEARN"]
    assert learn and (learn[0].get("route") or {}).get("product") == "career"


# ---- student mode: learn and practice, not founder-by-default ----

def test_student_mode(db):
    practical = {"current_status": "student",
                 "professional": {"activities": ["research", "writing"]}}
    s, out = get_field(db, practical)
    assert out["situation"] == "student"
    shapes = {m["shape"] for m in all_moves(out)}
    assert "LEARN" in shapes
    assert "OPERATE" not in shapes, "a student is not a business operator"


# ---- Test 8: the LLM cannot smuggle in replacement claims ----

def test_llm_replacement_claims_are_rejected(db, monkeypatch):
    from app.intelligence import ai_leverage

    def hostile_generate(_db, prompt_version, structured_input):
        if prompt_version != "ai_leverage_naming_v1":
            return None            # other capabilities keep their fallbacks
        return {"summary": "AI can replace this professional entirely.",
                "moves": [{"key": m["key"],
                           "expectedChange": "AI replaces your clinical judgment."}
                          for m in structured_input["moves"]]}

    monkeypatch.setattr(ai_leverage.gateway, "generate", hostile_generate)
    s, out = get_field(db, EMPLOYED_PHYSICIAN)
    for m in all_moves(out):
        if m["humanPrimary"]:
            assert "replace" not in m["expectedChange"].lower(), \
                "a replacement claim survived the boundary"
    assert "replace" not in out["summary"]["line"].lower()


# ---- Test 9: feedback is evidence and reshapes prominence ----

def test_not_for_me_reduces_prominence(db):
    from app.intelligence import ai_leverage
    from app.models import DiscoveryFeedback
    s = make_session(db, practical=EMPLOYED_PHYSICIAN)
    out1 = ai_leverage.field(db, s, force=True)
    target = out1["now"][0]
    db.add(DiscoveryFeedback(session_id=s.id, subject_kind="ai_leverage",
                             subject_key=target["key"], answer="NOT_FOR_ME"))
    db.flush()
    out2 = ai_leverage.field(db, s, force=True)
    still_first = out2["now"] and out2["now"][0]["key"] == target["key"]
    assert not still_first, "'not for me' must reduce prominence"


def test_already_doing_is_marked(db):
    from app.intelligence import ai_leverage
    from app.models import DiscoveryFeedback
    s = make_session(db, practical=EMPLOYED_PHYSICIAN)
    out1 = ai_leverage.field(db, s, force=True)
    target = all_moves(out1)[0]
    db.add(DiscoveryFeedback(session_id=s.id, subject_kind="ai_leverage",
                             subject_key=target["key"], answer="ALREADY_DOING"))
    db.flush()
    out2 = ai_leverage.field(db, s, force=True)
    marked = [m for m in all_moves(out2) if m["key"] == target["key"]]
    assert not marked or marked[0]["alreadyDoing"] is True


# ---- the cache honours new facts and new feedback ----

def test_cache_invalidates_on_feedback(db):
    from app.intelligence import ai_leverage
    from app.models import DiscoveryFeedback
    s = make_session(db, practical=EMPLOYED_PHYSICIAN)
    out1 = ai_leverage.field(db, s)          # computes + caches
    out_cached = ai_leverage.field(db, s)    # served from cache
    assert out_cached["provenance"]["computedAt"] == out1["provenance"]["computedAt"]
    db.add(DiscoveryFeedback(session_id=s.id, subject_kind="ai_leverage",
                             subject_key=all_moves(out1)[0]["key"],
                             answer="NOT_FOR_ME"))
    db.flush()
    out2 = ai_leverage.field(db, s)          # feedback changed the key → recompute
    assert out2["provenance"]["computedAt"] != out1["provenance"]["computedAt"]


# ---- clarification popups: asked only when genuinely unknown ----

def test_popup_only_when_unknown(db):
    # technical capability unknown + medium-complexity moves → one small popup
    practical = {
        "current_status": "employed_good",
        "current_occupation_title": "operations manager",
        "professional": {"domain": "operations",
                         "activities": ["operations", "reporting",
                                        "coordination", "scheduling"]},
    }
    s, out = get_field(db, practical)
    if any(m["mode"] == "UNKNOWN" for m in all_moves(out)):
        assert out["needsClarification"] is not None
        assert out["needsClarification"]["id"] == "ai_implement_pref"
    # answering through the shared popup path resolves it
    from app import my_unbify
    assert my_unbify.apply_popup(db, s, "ai_implement_pref", "self")
    from app.intelligence import ai_leverage
    out2 = ai_leverage.field(db, s, force=True)
    assert all(m["mode"] != "UNKNOWN" for m in all_moves(out2))
    assert (out2["needsClarification"] or {}).get("id") != "ai_implement_pref"


def test_no_implement_popup_when_capability_known(db):
    s, out = get_field(db, BUILDER)   # works_with_software + builds_things
    nc = out["needsClarification"]
    assert nc is None or nc["id"] != "ai_implement_pref", \
        "never ask what the profile already knows"


# ---- Test 37: technical-bias regression — structure holds across worlds,
#      and nobody gets software ideas because AI is involved ----

_REGRESSION_WORLDS = [
    ("physician", "health", ["clinical consultation", "documentation",
                             "case analysis"]),
    ("lawyer", "legal", ["contract review", "legal research",
                         "client communication"]),
    ("teacher", "education", ["lesson planning", "assessment",
                              "parent communication"]),
    ("architect", "architecture", ["design", "site coordination",
                                   "documentation"]),
    ("venture investor", "finance", ["deal sourcing", "due diligence",
                                     "investment memos"]),
    ("consultant", "operations", ["process analysis", "workshops",
                                  "reporting"]),
    ("researcher", "research", ["literature review", "experiments",
                                "grant writing"]),
    ("software engineer", "software", ["coding", "code review",
                                       "system design"]),
    ("founder", "logistics", ["operations", "sales", "customer support"]),
    ("student", "", ["research", "writing"]),
]

_TECH_WORDS = ("coding", "software", "debugging", "programming")


def test_bias_regression_structure_and_domain_relevance(db):
    from app.intelligence import ai_leverage
    for title, domain, activities in _REGRESSION_WORLDS:
        practical = {
            "current_occupation_title": title,
            "current_status": ("student" if title == "student" else
                               "founder" if title == "founder" else "employed_good"),
            "professional": {"domain": domain, "activities": activities},
        }
        s = make_session(db, practical=practical)
        out = ai_leverage.field(db, s, force=True)
        moves = all_moves(out)
        assert moves, f"{title}: the field must not come back empty"
        for m in moves:
            # consistent structure: leverage → implementation mode → next step
            assert m["shape"] in ai_leverage._SHAPE_LABEL
            assert m["mode"] in ai_leverage.MODES
            assert m["firstExperiment"]
            assert m["aiRole"] and m["humanRole"]
            # domain relevance: a task move anchors to the person's own
            # activity; nobody gets coding ideas without technical evidence
            if any(w in m["activity"] for w in _TECH_WORDS):
                assert title == "software engineer", \
                    f"{title} got a technical move: {m['activity']}"


# ---- the HTTP surface (spec §35-§36) ----

def _drive_to_workspace(client):
    """Reuse the journey driver to reach DISCOVER_WORKSPACE legitimately."""
    from tests.test_journey import drive_response
    from tests.ownership import claim
    data = client.post("/v1/discover/sessions", json={}).json()
    sid = data["sessionId"]
    for _ in range(80):
        it = data["interaction"]
        if it["type"] == "workspace":
            break
        if it["type"] in ("chapter_transition", "chapter_closing",
                          "story_close", "materialization"):
            if it["type"] == "materialization":
                claim(client, sid)
            data = client.post(f"/v1/discover/sessions/{sid}/advance",
                               json={"to": it["next"]}).json()
            continue
        data = client.post(
            f"/v1/discover/sessions/{sid}/responses",
            json={"interactionId": it["id"], "response": drive_response(it),
                  "elapsedMs": 3000}).json()
    return sid


def test_endpoint_gated_then_serves_field(client):
    sid = _drive_to_workspace(client)
    out = client.get(f"/v1/my-unbify/{sid}/ai-leverage").json()
    for key in ("summary", "now", "next", "beyond", "implementationModes",
                "productRoutes", "needsClarification", "provenance"):
        assert key in out
    assert out["summary"]["line"]
    # internals never leak
    for m in out["now"] + out["next"] + out["beyond"]:
        assert "_scorecard" not in m and "_prominence" not in m


def test_endpoint_refused_before_workspace(client):
    data = client.post("/v1/discover/sessions", json={}).json()
    r = client.get(f"/v1/my-unbify/{data['sessionId']}/ai-leverage")
    assert r.status_code == 409


def test_feedback_endpoint_accepts_ai_leverage_vocab(client):
    sid = _drive_to_workspace(client)
    out = client.get(f"/v1/my-unbify/{sid}/ai-leverage").json()
    moves = out["now"] + out["next"] + out["beyond"]
    key = moves[0]["key"] if moves else "augment:documentation"
    r = client.post(f"/v1/discover/sessions/{sid}/intelligence/feedback",
                    json={"subjectKind": "ai_leverage", "subjectKey": key,
                          "answer": "ALREADY_DOING"})
    assert r.status_code == 200
    r = client.post(f"/v1/discover/sessions/{sid}/intelligence/feedback",
                    json={"subjectKind": "ai_leverage", "subjectKey": key,
                          "answer": "LOVE_IT"})
    assert r.status_code == 422


def test_workspace_action_serves_the_field(db):
    from app import workspace
    s = make_session(db, practical=EMPLOYED_PHYSICIAN)
    out = workspace.action_content(db, s, "ai_leverage")
    assert out["kind"] == "ai_leverage"
    assert out["headline"] == "What AI unlocks for you"
    assert all_moves(out)
