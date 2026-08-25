"""MY UNBIFY: product routes are capability conditions over the existing
profile — never personas, never professions, never the LLM. The popup engine
asks the one smallest question that would change routing, or nothing. The
mandatory cases from the activation spec (§45-48)."""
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


def get_routes(db, practical, dims=None):
    from app import my_unbify
    return my_unbify.routes(db, make_session(db, practical=practical, dims=dims))


def tiers(out):
    result = {}
    for tier in ("primary", "secondary", "optional", "future", "notReady"):
        for r in out[tier]:
            result[r["product"]] = tier
    return result


FOUNDER = {"current_status": "founder", "builds_things": True,
           "commercial_evidence": True}
CLINIC_OWNER = {"current_status": "practice_owner", "runs_own_practice": True,
                "practice_kind": "clinic", "career_continuity": "preserve",
                "professional": {"domain": "health"}}


# ---- Test 1: founder + unknown team → the team popup, first ----

def test_founder_unknown_team_asks_team_popup(db):
    out = get_routes(db, FOUNDER)
    assert out["needsClarification"]
    assert out["nextPopup"]["id"] == "team_state"
    assert set(out["nextPopup"]["routesAffected"]) == {"brain", "suite"}


# ---- Tests 2/3 + §46: solo vs team founder route differently ----

def test_founder_solo_vs_team_routes_differ(db):
    from app import my_unbify
    solo = make_session(db, practical=FOUNDER)
    team = make_session(db, practical=FOUNDER)
    assert my_unbify.apply_popup(db, solo, "team_state", "just_me")
    assert my_unbify.apply_popup(db, team, "team_state", "6_20")
    out_solo, out_team = my_unbify.routes(db, solo), my_unbify.routes(db, team)
    t_solo, t_team = tiers(out_solo), tiers(out_team)
    assert t_solo.get("suite") in ("primary", "secondary")
    assert t_solo.get("brain") == "future", \
        "Brain is not sold to a solo operator — it waits for context to grow"
    assert t_team.get("brain") in ("secondary", "notReady", "primary"), \
        "a team makes organizational memory a live question"
    assert t_solo != t_team, "one answer must change the routing (spec §46)"
    # with a team known, the next uncertainty is knowledge complexity
    assert out_team["nextPopup"] and out_team["nextPopup"]["id"] in (
        "knowledge_complexity", "builder_intent", "build_need")


# ---- Test 9: stated knowledge complexity makes Brain strong ----

def test_knowledge_complexity_strengthens_brain(db):
    from app import my_unbify
    s = make_session(db, practical=FOUNDER)
    my_unbify.apply_popup(db, s, "team_state", "6_20")
    my_unbify.apply_popup(db, s, "knowledge_complexity", "yes")
    out = my_unbify.routes(db, s)
    brain = next(r for r in out["primary"] + out["secondary"]
                 if r["product"] == "brain")
    assert "stated_knowledge_problem" in brain["reasonCodes"]
    # and a stated "not really" caps it
    s2 = make_session(db, practical=FOUNDER)
    my_unbify.apply_popup(db, s2, "team_state", "6_20")
    my_unbify.apply_popup(db, s2, "knowledge_complexity", "not_really")
    out2 = my_unbify.routes(db, s2)
    assert tiers(out2).get("brain") not in ("primary", "secondary")


# ---- Tests 4/5: students ----

def test_student_routes_to_career(db):
    out = get_routes(db, {"current_status": "student"})
    assert tiers(out).get("career") == "primary"


def test_student_builder_gets_career_plus_marketplace(db):
    out = get_routes(db, {"current_status": "student", "builds_things": True,
                          "works_with_software": True})
    t = tiers(out)
    assert t.get("career") == "primary"
    assert t.get("marketplace_build") in ("secondary", "notReady", "optional")
    # the missing piece is intent, and the popup asks exactly that
    assert out["nextPopup"] and out["nextPopup"]["id"] == "builder_intent"


# ---- Test 6: laid off / between roles ----

def test_between_roles_career_with_income_bridge(db):
    from app import my_unbify
    s = make_session(db, practical={"current_status": "between",
                                    "builds_things": True})
    out = my_unbify.routes(db, s)
    assert tiers(out).get("career") == "primary"
    my_unbify.apply_popup(db, s, "builder_intent", "yes")
    my_unbify.apply_popup(db, s, "career_focus", "both")
    out2 = my_unbify.routes(db, s)
    build = next(r for r in out2["primary"] + out2["secondary"]
                 if r["product"] == "marketplace_build")
    assert "income_bridge" in build["reasonCodes"], \
        "building is offered as a bridge, grounded in stated focus"


# ---- Test 7: stated build/earn intent ----

def test_stated_builder_intent_strengthens_marketplace_build(db):
    from app import my_unbify
    s = make_session(db, practical={"current_status": "employed_good",
                                    "builds_things": True})
    my_unbify.apply_popup(db, s, "builder_intent", "yes")
    out = my_unbify.routes(db, s)
    assert tiers(out).get("marketplace_build") in ("primary", "secondary")
    # ...and a stated no is a no
    s2 = make_session(db, practical={"current_status": "employed_good",
                                     "builds_things": True})
    my_unbify.apply_popup(db, s2, "builder_intent", "not_now")
    out2 = my_unbify.routes(db, s2)
    assert tiers(out2).get("marketplace_build") is None or \
        tiers(out2).get("marketplace_build") == "notReady" or \
        "marketplace_build" in out2["notRelevant"]


# ---- Test 8: business owner with a build need ----

def test_owner_with_build_need_routes_marketplace_need(db):
    from app import my_unbify
    s = make_session(db, practical=dict(CLINIC_OWNER))
    my_unbify.apply_popup(db, s, "team_state", "2_5")
    my_unbify.apply_popup(db, s, "build_need", "yes")
    out = my_unbify.routes(db, s)
    t = tiers(out)
    assert t.get("suite") in ("primary", "secondary")
    assert t.get("marketplace_need") in ("primary", "secondary")


# ---- the clinic owner is an operator, domain-neutrally (spec §12) ----

def test_practice_owner_is_an_operator_without_profession_logic(db):
    out = get_routes(db, dict(CLINIC_OWNER))
    t = tiers(out)
    assert t.get("suite") in ("primary", "secondary"), \
        "a clinic owner operates a real organization — same condition as any founder"
    assert t.get("career") not in ("primary", "secondary"), \
        "someone preserving and growing their world is not career-searching"
    assert out["nextPopup"]["id"] == "team_state"


# ---- §50: no product can be relevant, and that is a valid outcome ----

def test_no_product_is_a_valid_outcome(db):
    out = get_routes(db, {"current_status": "employed_good",
                          "career_continuity": "preserve",
                          "professional": {"domain": "health"}})
    assert out["noProductClearlyRelevant"] is True
    assert not out["primary"]


# ---- Test 10: the LLM plays no part in routing ----

def test_llm_cannot_determine_routing():
    import inspect
    from app import my_unbify
    src = inspect.getsource(my_unbify)
    assert "gateway" not in src and "llm" not in src.replace("LLM", ""), \
        "routing must be deterministic — the model narrates, never routes"


# ---- §47: laid off vs stable-employed differ ----

def test_between_vs_employed_career_urgency(db):
    between = get_routes(db, {"current_status": "between"})
    employed = get_routes(db, {"current_status": "employed_good",
                               "career_continuity": "preserve"})
    assert tiers(between).get("career") == "primary"
    assert tiers(employed).get("career") not in ("primary", "secondary")


# ---- §48: same capability, different context ----

def test_same_developer_capability_different_context(db):
    dev = {"builds_things": True, "works_with_software": True,
           "hands_on_technical": True}
    student = get_routes(db, {**dev, "current_status": "student"})
    founder = get_routes(db, {**dev, "current_status": "founder",
                              "commercial_evidence": True})
    between = get_routes(db, {**dev, "current_status": "between"})
    assert tiers(student).get("career") == "primary"
    assert tiers(founder).get("suite") in ("primary", "secondary")
    assert tiers(founder).get("career") not in ("primary",)
    assert tiers(between).get("career") == "primary"
    assert (tiers(student), tiers(founder), tiers(between)) == \
        (tiers(student), tiers(founder), tiers(between))
    assert tiers(student) != tiers(founder) != tiers(between)


# ---- popups: never ask what is already known ----

def test_no_popup_when_everything_is_known(db):
    from app import my_unbify
    s = make_session(db, practical={**FOUNDER,
                                    "_situation": {"team_size": "just_me"},
                                    "_routing": {"builder_intent": "not_now",
                                                 "build_need": "not_really"}})
    out = my_unbify.routes(db, s)
    assert out["nextPopup"] is None
    assert out["needsClarification"] is False


def test_popup_rejects_unknown_option(db):
    from app import my_unbify
    s = make_session(db, practical=FOUNDER)
    assert my_unbify.apply_popup(db, s, "team_state", "everyone") is False
    assert my_unbify.apply_popup(db, s, "no_such_popup", "yes") is False


# ---- HTTP: the real API flow ----

def test_http_routes_popup_and_activation_flow(db, client):
    s = make_session(db, practical=dict(FOUNDER))
    db.commit()
    r = client.get(f"/v1/my-unbify/{s.id}/routes")
    assert r.status_code == 200
    out = r.json()
    assert out["nextPopup"]["id"] == "team_state"
    r2 = client.post(f"/v1/my-unbify/{s.id}/popup",
                     json={"popupId": "team_state", "optionId": "6_20"})
    assert r2.status_code == 200
    updated = r2.json()
    assert tiers(updated).get("brain") is not None or \
        updated["nextPopup"]["id"] == "knowledge_complexity"
    r3 = client.post(f"/v1/my-unbify/{s.id}/activate",
                     json={"product": "suite", "action": "explored"})
    assert r3.status_code == 200
    from app.models import DiscoveryFeedback
    row = (db.query(DiscoveryFeedback)
           .filter_by(session_id=s.id, subject_kind="product_route").first())
    assert row and row.subject_key == "suite"


def test_http_gated_before_workspace(client):
    data = client.post("/v1/discover/sessions", json={}).json()
    r = client.get(f"/v1/my-unbify/{data['sessionId']}/routes")
    assert r.status_code == 409


# ---- every surfaced route is explainable (spec §34) ----

def test_routes_are_explainable(db):
    out = get_routes(db, dict(CLINIC_OWNER))
    for r in out["primary"] + out["secondary"]:
        assert r["reasonCodes"], f"{r['product']} surfaced without reasons"
        assert r["because"]
        assert 0 < r["confidence"] <= 0.95
        assert r["need"], "the need comes before the product name (spec §42)"
