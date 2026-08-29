"""OPPORTUNITY ENGINE V5: the Radar answers "where is the opportunity from
the position you already hold", Explore answers "which future is worth
exploring" — same profile, structurally separated spaces. Eligibility runs
BEFORE ranking, so semantic similarity, AI leverage and market demand can
never override the person's stated world. No profession is hardcoded: the
same synthetic candidate behaves differently under different continuity."""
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


PHYSICIAN = {"current_occupation_title": "physician",
             "professional": {"domain": "health", "industry": "healthcare",
                              "activities": ["diagnosis", "patient care"]}}


def physician(db, continuity=None, **extra):
    pc = {**PHYSICIAN, **extra}
    if continuity:
        pc["career_continuity"] = continuity
    return make_session(db, practical=pc, dims={"domain_expertise": dim(0.7, 0.7)})


def world_of(db, s):
    from app.intelligence import current_world, profile as profile_svc
    return current_world.read(s, profile_svc.extract(db, s)["profile"])


# A synthetic wrong-world candidate with everything the old ranker loved:
# top semantic bait, top AI leverage, and a title that resolves to official
# high-growth market evidence in the seed data.
SECURITY_ENGINEER = {
    "title": "Security Engineer", "type": "career",
    "required_capabilities": ["pattern recognition", "communication",
                              "systems troubleshooting", "risk assessment"],
    "why_from_profile": "synthetic adversarial candidate",
    "ai_leverage": 0.95, "automation_risk": 0.2, "human_advantage": 0.6,
    "search_terms": ["security engineer"],
}
CLINIC_GROWTH = {
    "title": "Grow the clinic: capacity, clients and outcomes",
    "type": "business", "shape": "practice_growth",
    "required_capabilities": ["diagnosis", "patient care", "operations"],
    "why_from_profile": "growth of the existing practice",
    "ai_leverage": 0.45, "automation_risk": 0.3, "human_advantage": 0.85,
    "search_terms": ["health practice growth"],
}
TRANSITION_OUT = {
    "title": "Move into technology product management",
    "type": "transition", "shape": "career_transition",
    "required_capabilities": ["communication", "prioritization"],
    "why_from_profile": "synthetic transition candidate",
    "ai_leverage": 0.7, "automation_risk": 0.3, "human_advantage": 0.6,
    "search_terms": ["product manager"],
}


def run_with_candidates(db, session, candidates, monkeypatch):
    """Drive the real pipeline with a controlled candidate set — the gate,
    spaces, ranking and payload are all the production path."""
    from app.intelligence import candidates as cand_svc, pipeline

    def fake_generate(_db, _s, _p, emerging=None, nature=None, world=None):
        return {"candidates": [c for c in (cand_svc._clean(x) for x in candidates) if c],
                "basis": "llm"}

    monkeypatch.setattr(cand_svc, "generate", fake_generate)
    return pipeline.run(db, session, force=True)


# ---- space selection is dynamic, from continuity + direction ----

def test_space_selection_follows_continuity(db):
    from app.intelligence import spaces
    preserve = spaces.select(world_of(db, physician(db, "preserve")))
    switch = spaces.select(world_of(db, physician(db, "switch")))
    unknown = spaces.select(world_of(db, physician(db)))
    assert preserve["primary"] == "currentWorld"
    assert preserve["weights"]["currentWorld"] > preserve["weights"]["newWorld"]
    assert switch["primary"] == "newWorld"
    assert switch["weights"]["newWorld"] > switch["weights"]["currentWorld"]
    assert unknown["primary"] is None, "no stated world-direction, no forced primary"


# ---- §37: high semantic/AI/market can never beat the stated world ----

def test_adversarial_security_engineer_never_leads_for_preserving_physician(db, monkeypatch):
    s = physician(db, "preserve")
    out = run_with_candidates(db, s, [CLINIC_GROWTH, SECURITY_ENGINEER], monkeypatch)
    recs = out["recommendations"]
    assert recs[0]["title"] == CLINIC_GROWTH["title"], \
        "the primary space leads regardless of the adversary's AI/market scores"
    se = next(r for r in recs if r["title"] == "Security Engineer")
    assert se["space"] == "newWorld"
    assert se["domainRelationship"] == "new_domain"
    assert out["spaces"]["currentWorld"][0] == CLINIC_GROWTH["title"]
    assert "Security Engineer" in out["spaces"].get("newWorld", [])


# ---- §38: the SAME candidate becomes eligible when the person is leaving ----

def test_same_candidate_eligible_for_switching_physician(db, monkeypatch):
    s = physician(db, "switch")
    out = run_with_candidates(db, s, [CLINIC_GROWTH, SECURITY_ENGINEER], monkeypatch)
    assert out["spaceSelection"]["primary"] == "newWorld"
    assert out["recommendations"][0]["title"] == "Security Engineer", \
        "for a stated switch, the new-world space leads — no hardcoded suppression"
    assert not out["rejected"]


# ---- §33: generated transition candidates are REJECTED, not down-ranked ----

def test_transition_candidate_rejected_under_explicit_preserve(db, monkeypatch):
    s = physician(db, "preserve")
    out = run_with_candidates(db, s, [CLINIC_GROWTH, TRANSITION_OUT], monkeypatch)
    assert all(r["title"] != TRANSITION_OUT["title"] for r in out["recommendations"])
    assert out["rejected"] and out["rejected"][0]["title"] == TRANSITION_OUT["title"]
    assert "career transition" in out["rejected"][0]["reason"]


def test_transition_candidate_allowed_when_switching(db, monkeypatch):
    s = physician(db, "switch")
    out = run_with_candidates(db, s, [TRANSITION_OUT], monkeypatch)
    assert any(r["title"] == TRANSITION_OUT["title"] for r in out["recommendations"])
    assert not out["rejected"]


def test_llm_basis_cannot_override_eligibility(db, monkeypatch):
    """The gate runs on the candidate STRUCTURE — an 'llm' basis gets no
    special trust (spec §43.10)."""
    s = physician(db, "preserve")
    out = run_with_candidates(db, s, [TRANSITION_OUT], monkeypatch)
    assert out["meta"]["candidateBasis"] == "llm"
    assert not out["recommendations"] or all(
        r["title"] != TRANSITION_OUT["title"] for r in out["recommendations"])
    assert out["rejected"]


# ---- §14/§16: same profession, different intent → different spaces ----

def test_physician_intents_produce_different_spaces(db):
    from app.intelligence import pipeline
    outs = {}
    for label, continuity in (("improve", "preserve"), ("leave", "switch"), ("unsure", None)):
        outs[label] = pipeline.run(db, physician(db, continuity), force=True)
    assert outs["improve"]["spaceSelection"]["primary"] == "currentWorld"
    assert outs["leave"]["spaceSelection"]["primary"] == "newWorld"
    assert outs["unsure"]["spaceSelection"]["primary"] is None
    improve_shapes = {r["shape"] for r in outs["improve"]["recommendations"]}
    assert improve_shapes & {"practice_growth", "operational_improvement",
                             "service_expansion", "team_building",
                             "specialization", "technology_enablement"}
    assert not any(r["shape"] in ("practice_growth", "service_expansion")
                   for r in outs["leave"]["recommendations"])


# ---- §17: different professions, same grow direction — shared shapes,
#          domain-specific opportunities ----

def test_grow_direction_generalizes_across_professions(db):
    from app.intelligence import pipeline
    worlds = {
        "lawyer": {"professional": {"domain": "legal"}, "practice_kind": "firm",
                   "runs_own_practice": True, "current_status": "practice_owner",
                   "career_continuity": "preserve"},
        "architect": {"professional": {"domain": "architecture"}, "practice_kind": "studio",
                      "runs_own_practice": True, "current_status": "practice_owner",
                      "career_continuity": "preserve"},
    }
    shape_sets, title_sets = {}, {}
    for name, pc in worlds.items():
        out = pipeline.run(db, make_session(db, practical=pc), force=True)
        shape_sets[name] = {r["shape"] for r in out["recommendations"] if r["shape"]}
        title_sets[name] = {r["title"] for r in out["recommendations"]}
    shared = shape_sets["lawyer"] & shape_sets["architect"]
    assert "practice_growth" in shared, "the shapes are universal"
    assert title_sets["lawyer"] != title_sets["architect"], \
        "the concrete opportunities stay domain-specific"


# ---- §41: an unfamiliar profession still works ----

def test_unfamiliar_profession_still_gets_a_sensible_world(db):
    from app import interpretation, professional
    from app.intelligence import pipeline
    s = make_session(db)
    text = ("I am a marine biologist and I run my own research consultancy. "
            "I want to grow it.")
    interpretation.interpret_free_text(db, s, text)
    professional.extract_profession(db, s, text)
    out = pipeline.run(db, s, force=True)
    assert out["profile"]["currentWorld"]["continuity"]["preference"] in (
        "preserve_current_profession", "mostly_preserve")
    assert out["recommendations"], "no seeded taxonomy entry, still a real map"
    assert out["spaceSelection"]["primary"] == "currentWorld"
    assert any(r["space"] == "currentWorld" for r in out["recommendations"])


# ---- world matching (Engine B) respects continuity ----

def _occ_candidate(label, fit, current=False, transition=False, work_class="knowledge",
                   augment=0.5, exposure=0.3):
    return {"occupationId": f"occ_{label.lower().replace(' ', '_')}", "label": label,
            "workClass": work_class, "pathway": "employment", "pathwayLabel": "employed role",
            "capabilityFit": fit, "transfers": [], "missing": [],
            "isCurrentField": current, "isKnownTransition": transition,
            "licensing": {"required": False, "eligible": True, "note": None},
            "selfEmployment": 0.2,
            "market": {"demand": None, "confidence": 0.0, "freshnessDays": None,
                       "geography": None, "conflicts": [], "snapshotVersion": None},
            "ai": {"automationExposure": exposure, "augmentationPotential": augment}}


def test_matching_rank_holds_the_current_world(db):
    from app.world import matching
    s = make_session(db, practical={**PHYSICIAN, "career_continuity": "preserve"})
    own = _occ_candidate("Physician", 0.5, current=True, work_class="clinical")
    away = _occ_candidate("Security Engineer", 0.75, augment=0.9, exposure=0.2)
    ranked = matching.rank([away, own], s)
    assert ranked[0]["label"] == "Physician", \
        "higher capability fit + AI bonus must not beat the person's own world"
    assert ranked[1]["factors"]["world_continuity"] < 0


def test_possibilities_list_is_no_longer_occupation_first(db):
    from app import explore
    s = make_session(db, practical={**PHYSICIAN, "career_continuity": "preserve",
                                    "current_status": "employed_good"})
    out = explore.possibilities(db, s)
    if out["status"] != "ok":
        pytest.skip("no world coverage in this seed")
    items = out["items"]
    assert items[0]["relationship"] == "within_current_domain"
    # the structural guarantee (spec §10/§36): every same-world row ranks
    # above every different-world row, and the different-world presence is
    # capped to the weight-allocated exploration slot — one visible row of
    # "further beyond", never the flood of trades and tech from the
    # original failure (physician, security engineer, plumber, …)
    rels = [i["relationship"] for i in items]
    first_new = rels.index("new_domain") if "new_domain" in rels else len(rels)
    assert all(r == "new_domain" for r in rels[first_new:]), \
        "different-world occupations only ever trail the person's own world"
    assert rels.count("new_domain") <= 1, "exploration is one slot, not a flood"
    assert "groups" in out


# ---- §23: first experiments follow the opportunity shape ----

def test_first_experiment_follows_shape():
    from app.intelligence.explain import _fallback
    growth = _fallback({"shape": "practice_growth", "skillOverlap": {}})
    tech = _fallback({"shape": "technology_enablement", "skillOverlap": {}})
    transition = _fallback({"shape": "career_transition", "skillOverlap": {}})
    steps = {growth["firstStep"], tech["firstStep"], transition["firstStep"]}
    assert len(steps) == 3, "different shapes get different experiments"
    assert "two honest hours" not in growth["firstStep"]
    assert "constrained" in growth["firstStep"]
    assert "judgment" in tech["firstStep"]
    assert "shadowing" in transition["firstStep"]


def test_life_card_experiment_is_pathway_specific():
    from app.workspace import _written_experiment

    class _Opp:
        title = "Own practice — practice ownership"
        pathway_type = "practice_ownership"
    step = _written_experiment(_Opp())
    assert "two honest hours" not in step
    assert "pay" in step or "Quote" in step


# ---- HTTP-level: the physician regression through the real API ----

def test_http_physician_preserve_radar(db, client):
    s = make_session(db, practical={**PHYSICIAN, "career_continuity": "preserve",
                                    "runs_own_practice": True,
                                    "practice_kind": "clinic",
                                    "current_status": "practice_owner"})
    db.commit()
    r = client.get(f"/v1/discover/sessions/{s.id}/intelligence/recommendations?force=true")
    assert r.status_code == 200
    out = r.json()
    assert out["spaceSelection"]["primary"] == "currentWorld"
    assert out["spaces"].get("currentWorld"), "the primary space is populated"
    top3 = out["recommendations"][:3]
    assert all(rec["space"] == "currentWorld" for rec in top3)
    assert all(not rec["continuityConflict"] for rec in top3)
    # eligibility and classification explain exclusions — not silent absence
    for rej in out["rejected"]:
        assert rej["reason"]
