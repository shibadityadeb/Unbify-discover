"""DOMAIN-AGNOSTIC V4 (spec §38-42, §56): the system understands ANY
profession's current world, preserves it when the person says so, and opens
new domains only when they ask. The four canonical users:

  A  doctor, owns a clinic, wants to grow it, will not leave medicine
  B  doctor who wants to leave medicine for technology
  C  engineer who wants to become a founder
  D  lawyer staying a lawyer, building a larger practice

Same intelligence core, no per-profession flow — and A/B (same profession,
different intent) must produce radically different maps, while preserve-mode
users never see career switches at the top."""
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


def make_session(db, dims=None, practical=None, status="DISCOVER_WORKSPACE"):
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


def tell(db, s, text):
    """Feed one free-text statement through BOTH extraction paths, as the
    journey does."""
    from app import interpretation, professional
    interpretation.interpret_free_text(db, s, text)
    professional.extract_profession(db, s, text)


DOCTOR_PRESERVE = ("I am a doctor. I run my own clinic. I don't want to "
                   "leave medicine. I want to grow what I already have.")
DOCTOR_SWITCH = ("I am a doctor but I want to leave medicine and build a "
                 "technology company.")
LAWYER_GROW = "I want to stay a lawyer but build a much larger practice."
ENGINEER_SWITCH = "I'm tired of software engineering and want to move into investing."


# ---- capture: the profession is stored, never erased ----

def test_clinic_owner_is_practice_owner_not_founder(db):
    s = make_session(db)
    tell(db, s, DOCTOR_PRESERVE)
    pc = s.practical_context
    assert pc["runs_own_practice"] is True
    assert pc["practice_kind"] == "clinic"
    assert pc["current_status"] == "practice_owner", \
        "'I run my own clinic' must not collapse into a bare founder status"
    assert pc["career_continuity"] == "preserve"
    assert (pc.get("professional") or {}).get("domain") == "health"


def test_explicit_dont_leave_never_reads_as_switch(db):
    from app.interpretation import _pass_a_heuristic
    facts = _pass_a_heuristic("I don't want to leave medicine")["explicit"]
    assert facts.get("career_continuity") == "preserve"


def test_switch_statements_read_as_switch(db):
    s = make_session(db)
    tell(db, s, DOCTOR_SWITCH)
    assert s.practical_context["career_continuity"] == "switch"


def test_continuity_is_correctable(db):
    s = make_session(db)
    tell(db, s, DOCTOR_PRESERVE)
    assert s.practical_context["career_continuity"] == "preserve"
    tell(db, s, "Actually I changed my mind — I want to leave medicine.")
    assert s.practical_context["career_continuity"] == "switch", \
        "the latest explicit continuity statement is the authoritative one"


def test_engineer_keyword_no_longer_hijacks_domain(db):
    from app.professional import heuristic_extract
    assert heuristic_extract("I'm a biomedical engineer at a hospital")["domain"] == "health"
    assert heuristic_extract("I'm a software developer")["domain"] == "software"
    assert heuristic_extract("I'm a lawyer with my own firm")["domain"] == "legal"


# ---- current world: identity + continuity + direction ----

def test_world_read_doctor_preserve(db):
    from app.intelligence import current_world, profile as profile_svc
    s = make_session(db)
    tell(db, s, DOCTOR_PRESERVE)
    profile = profile_svc.extract(db, s)["profile"]
    w = current_world.read(s, profile)
    assert w["known"]
    assert "practice_owner" in w["identity"]["secondaryRoles"]
    assert w["identity"]["ownership"] == "owner_operator"
    assert "clinic" in w["identity"]["domainTerms"]
    assert w["continuity"]["preference"] == "preserve_current_profession"
    assert w["continuity"]["explicit"] is True
    assert w["direction"]["direction"] == "grow"
    assert w["direction"]["target"] == "current_profession"


def test_world_read_unknown_stays_unknown(db):
    from app.intelligence import current_world
    s = make_session(db)
    w = current_world.read(s, {})
    assert w["continuity"]["preference"] == "unknown"
    fit = current_world.fit({"title": "anything"}, w)
    assert fit["known"] is False, "no world evidence must mean unscored, not low"


def test_domain_relationship_and_guardrail(db):
    from app.intelligence import current_world, profile as profile_svc
    s = make_session(db)
    tell(db, s, DOCTOR_PRESERVE)
    profile = profile_svc.extract(db, s)["profile"]
    w = current_world.read(s, profile)
    within = {"title": "Grow the clinic: capacity, clients and outcomes",
              "searchTerms": ["health practice growth"]}
    away = {"title": "SEO Specialist", "searchTerms": ["seo specialist"],
            "requiredCapabilities": ["keyword research", "link building"]}
    assert current_world.relationship(within, w) == "within_current_domain"
    assert current_world.relationship(away, w) == "new_domain"
    assert current_world.fit(within, w)["value"] > current_world.fit(away, w)["value"]
    assert current_world.switch_conflict("new_domain", w) is True
    assert current_world.switch_conflict("within_current_domain", w) is False


# ---- intent: "grow what I already do" is representable and authoritative ----

def test_grow_current_intent_from_continuity(db):
    from app.intelligence import opportunity_profile as op
    s = make_session(db, practical={"career_continuity": "preserve",
                                    "current_status": "practice_owner",
                                    "runs_own_practice": True})
    read = op.intent_read(db, s, {"entrepreneurial_intent": "operating"})
    assert read["primary"]["intent"] == "grow_current", \
        "explicit continuity outranks the operating->independence inference"
    within = op.intent_fit({"type": "career",
                            "domainRelationship": "within_current_domain"}, read)
    away = op.intent_fit({"type": "career",
                          "domainRelationship": "new_domain"}, read)
    assert within["value"] >= 0.9
    assert away["value"] <= 0.2


def test_operating_owner_careers_not_penalized_when_growing(db):
    from app.intelligence import opportunity_profile as op
    s = make_session(db, practical={"career_continuity": "preserve"})
    read = op.intent_read(db, s, {"entrepreneurial_intent": "operating"})
    fit = op.intent_fit({"type": "career"}, read)   # relationship unknown
    assert fit["value"] > 0.35, \
        "a clinic owner growing their practice is not 'actively leaving employment'"


def test_switch_intent_opens_new_domains(db):
    from app.intelligence import opportunity_profile as op
    s = make_session(db, practical={"career_continuity": "switch"})
    read = op.intent_read(db, s, {"entrepreneurial_intent": "none"})
    assert read["primary"]["intent"] == "career_switch"
    away = op.intent_fit({"type": "career",
                          "domainRelationship": "new_domain"}, read)
    within = op.intent_fit({"type": "career",
                            "domainRelationship": "within_current_domain"}, read)
    assert away["value"] > within["value"]


def test_direction_question_offers_growth(db):
    from app.insights import DIRECTION_QUESTION
    assert any(o["id"] == "grow_current" for o in DIRECTION_QUESTION["options"])


# ---- ranker: the component exists, weights stay honest ----

def test_weights_include_current_world_and_sum_to_one():
    from app.intelligence.ranker import WEIGHTS
    assert "currentWorldFit" in WEIGHTS
    assert abs(sum(WEIGHTS.values()) - 1.0) < 1e-9


def test_unknown_world_excluded_from_coverage():
    from app.intelligence import ranker
    comps = ranker.components({"overall": 0.5}, {"aiLeverage": 0.5, "humanAdvantage": 0.5},
                              {}, {}, current_world={"value": 0.0, "known": False})
    scored = ranker.score(comps)
    assert "currentWorldFit" in scored["coverage"]["unscored"]


# ---- the futures map: continuity is measured, not proxied ----

def test_path_evolution_not_preempted_by_ai_leverage():
    from app.intelligence.pipeline import _path
    assert _path("career", 0.6, 0.9, "within_current_domain", True) == "evolution"
    assert _path("business", 0.6, 0.9, "within_current_domain", True) == "evolution", \
        "growing your own practice is continuity, not a startup adventure"
    assert _path("career", 0.6, 0.9, "new_domain", False) == "leverage"


# ---- profession is context, not personality (spec §42) ----

def test_practice_owner_status_carries_no_trait_signals():
    from app.catalog import INTERACTIONS
    al = next(d for d in INTERACTIONS if d["id"] == "al_status")
    opt = next(o for o in al["content"]["options"] if o["id"] == "practice_owner")
    assert opt["signals"] == []


# ---- THE regression: the four canonical users, end to end ----

def _run(db, text, dims=None):
    from app.intelligence import pipeline
    s = make_session(db, dims=dims or {"domain_expertise": dim(0.7, 0.7)})
    tell(db, s, text)
    return s, pipeline.run(db, s, force=True)


def test_case_a_doctor_preserve_no_switch_at_top(db):
    s, out = _run(db, DOCTOR_PRESERVE)
    w = out["profile"]["currentWorld"]
    assert w["continuity"]["preference"] == "preserve_current_profession"
    recs = out["recommendations"]
    assert recs, "a preserve-mode user still gets a full opportunity map"
    top = recs[:3]
    assert all(not r["continuityConflict"] for r in top), \
        "explicit 'I don't want to leave medicine' bans new-domain tops"
    assert all(r["domainRelationship"] != "new_domain" for r in top)
    assert any(r["shape"] in ("practice_growth", "operational_improvement",
                              "service_expansion", "team_building",
                              "specialization", "technology_enablement")
               for r in top), "the top of the map is growth of the current world"
    assert "evolution" in out["futures"], \
        "the continuity future must exist for a person who asked for it"


def test_case_b_doctor_switch_opens_technology(db):
    s, out = _run(db, DOCTOR_SWITCH)
    w = out["profile"]["currentWorld"]
    assert w["continuity"]["preference"] == "actively_wants_switch"
    assert all(not r["continuityConflict"] for r in out["recommendations"]), \
        "a stated switch means new-domain candidates are never conflicted"
    shapes = {r["shape"] for r in out["recommendations"]}
    assert not shapes & {"practice_growth", "service_expansion"}, \
        "someone leaving medicine is not offered clinic growth"


def test_case_a_vs_b_same_profession_different_maps(db):
    _, out_a = _run(db, DOCTOR_PRESERVE)
    _, out_b = _run(db, DOCTOR_SWITCH)
    top_a = [r["title"] for r in out_a["recommendations"][:3]]
    top_b = [r["title"] for r in out_b["recommendations"][:3]]
    assert set(top_a) != set(top_b), \
        "same profession + different intent must produce different maps (spec §41)"


def test_case_d_lawyer_grow_stays_legal(db):
    s, out = _run(db, LAWYER_GROW)
    w = out["profile"]["currentWorld"]
    assert w["continuity"]["preference"] == "preserve_current_profession"
    top = out["recommendations"][:3]
    assert all(r["domainRelationship"] != "new_domain" for r in top)


def test_case_c_engineer_switch(db):
    s, out = _run(db, ENGINEER_SWITCH)
    assert out["profile"]["currentWorld"]["continuity"]["preference"] == \
        "actively_wants_switch"


def test_cross_domain_same_traits_different_worlds(db):
    """Spec §40: an identical latent profile in two different worlds must get
    different opportunity maps — the person is understood independently of
    profession, the opportunities in the context of it."""
    dims = {"autonomy": dim(0.6, 0.7), "mastery": dim(0.7, 0.7),
            "impact": dim(0.6, 0.6), "risk_tolerance": dim(0.2, 0.6)}
    _, doctor = _run(db, DOCTOR_PRESERVE, dims=dims)
    _, lawyer = _run(db, LAWYER_GROW, dims=dims)
    assert ([r["title"] for r in doctor["recommendations"][:3]]
            != [r["title"] for r in lawyer["recommendations"][:3]])


def test_undecided_user_stays_exploratory(db):
    """Spec §39 case 9: no stated world, no stated direction — nothing is
    conflicted, nothing pretends to know the world."""
    from app.intelligence import pipeline
    s = make_session(db, dims={"exploration": dim(0.5, 0.6)})
    out = pipeline.run(db, s, force=True)
    assert out["profile"]["currentWorld"]["continuity"]["preference"] == "unknown"
    assert all(not r["continuityConflict"] for r in out["recommendations"])
