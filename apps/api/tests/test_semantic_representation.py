"""Human Representation V2 (§32): per-construct semantic evidence with the
lexical fallback tests exercise, fusion through the ONE authoritative engine
without double-counting, corrections beating semantics, hybrid canonical +
generative retrieval through the same pipeline, semantic fit as a ranked
component, and hard constraints that no similarity can override."""
import pytest


@pytest.fixture()
def db(client):
    from app.db import SessionLocal
    s = SessionLocal()
    yield s
    s.rollback()
    s.close()


def ws_session(db, journey_status="SELF_DISCOVERY", dims=None, practical=None):
    from app.models import AnonymousIdentity, DiscoverSession
    anon = AnonymousIdentity()
    db.add(anon)
    db.flush()
    s = DiscoverSession(anon_id=anon.id, journey_status=journey_status,
                        dimensions=dims or {}, counters={},
                        practical_context=practical or {},
                        engagement={"skipped": 0})
    db.add(s)
    db.flush()
    return s


AUTONOMY_TEXT = "I want to be setting my own hours and rules for how the work gets done"


# ---- T1: per-construct semantic evidence, no answer→trait mapping ----

def test_semantic_scoring_supports_the_right_construct(db):
    from app import semantics
    scores = semantics.score_text(db, AUTONOMY_TEXT)
    assert scores, "clear autonomy language must produce a semantic reading"
    top = scores[0]
    assert top["dim"] == "autonomy" and top["delta"] > 0
    assert top["basis"] == "lexical", "test env exercises the fallback path"
    assert top["semanticVersion"] == "sem_v1" and top["ontologyVersion"] == "dims_v1"
    # unrelated constructs stay silent
    assert not any(s["dim"] == "empathy" for s in scores)


# ---- T2: fusion without double-counting ----

def test_semantic_and_llm_evidence_never_double_count(db):
    from app import semantics
    scores = semantics.score_text(db, AUTONOMY_TEXT)
    # the extractor already claimed autonomy for this response → excluded
    sem = semantics.candidate_evidence(scores, exclude_dims={"autonomy"})
    assert not any(e["dim"] == "autonomy" for e in sem)
    # without the claim, it becomes weak candidate evidence for the SAME engine
    sem2 = semantics.candidate_evidence(scores)
    autonomy = next(e for e in sem2 if e["dim"] == "autonomy")
    assert 0 < autonomy["weight"] <= semantics.MAX_SEMANTIC_WEIGHT
    assert autonomy["weight"] < 0.4, "semantic inference stays below default structured weight"


# ---- T3: explicit correction beats semantic inference ----

def test_correction_overrides_semantic_inference(db):
    from app import semantics
    from app.signals import apply_evidence
    s = ws_session(db)
    sem = semantics.candidate_evidence(semantics.score_text(db, AUTONOMY_TEXT))
    for _ in range(4):
        apply_evidence(db, s, [e for e in sem if e["dim"] == "autonomy"],
                       "semantic_inference")
    assert s.dimensions["autonomy"]["estimate"] > 0
    apply_evidence(db, s, [{"dim": "autonomy", "delta": -0.6, "weight": 1.4}],
                   "calibration_correction")
    assert s.dimensions["autonomy"]["estimate"] < 0, \
        "an explicit 'not me' must beat accumulated semantic similarity"
    # and the same semantic signal repeating afterwards is discounted echo —
    # it must not re-dominate the correction
    for _ in range(4):
        apply_evidence(db, s, [e for e in sem if e["dim"] == "autonomy"],
                       "semantic_inference")
    assert s.dimensions["autonomy"]["estimate"] < 0


# ---- T4 + T5: contradiction only when real; uncertainty honest ----

def test_semantic_evidence_alone_cannot_manufacture_contradiction_or_confidence(db):
    from app import semantics
    from app.signals import apply_evidence
    s = ws_session(db)
    sem = semantics.candidate_evidence(semantics.score_text(db, AUTONOMY_TEXT))
    apply_evidence(db, s, [e for e in sem if e["dim"] == "autonomy"],
                   "semantic_inference")
    d = s.dimensions["autonomy"]
    assert d["confidence"] < 0.2, \
        "one weak semantic reading must leave uncertainty high"
    # structured evidence the other way — semantics alone (weak, discounted)
    # never crosses the contradiction threshold, structured + semantic can
    for src in ("visual_choice", "scenario_choice", "forced_rank"):
        apply_evidence(db, s, [{"dim": "autonomy", "delta": -0.8, "weight": 0.7}], src)
    assert not any(c["dim"] == "autonomy" for c in s.contradictions), \
        "0.35-weight semantics must not fabricate a contradiction"
    for src in ("binary_tension", "object_sort", "spectrum"):
        apply_evidence(db, s, [{"dim": "autonomy", "delta": 0.8, "weight": 0.7}], src)
    c = next(c for c in s.contradictions if c["dim"] == "autonomy")
    assert "semantic_inference+" in c["sources"], \
        "the contradiction object must show the semantic contribution in its mix"


# ---- T6: opportunity semantic fit differs by person ----

def test_semantic_fit_distinguishes_opportunities():
    from app import semantics
    vectors = {"clinical care": [1.0, 0.0], "patient communication": [0.9, 0.2],
               "Clinical AI Specialist": [0.95, 0.1], "care coordination": [0.9, 0.15],
               "Blockchain Auditor": [0.0, 1.0], "smart contracts": [0.1, 0.97]}
    person = ["clinical care", "patient communication"]
    fit_clinical = semantics.semantic_fit(
        vectors, person, ["Clinical AI Specialist", "care coordination"])
    fit_chain = semantics.semantic_fit(
        vectors, person, ["Blockchain Auditor", "smart contracts"])
    assert fit_clinical > fit_chain
    assert semantics.semantic_fit(None, person, ["x"]) is None, \
        "no vectors → unscored, never faked"


# ---- T7: hard constraints override semantic similarity ----

def test_hard_constraint_beats_semantics(db):
    """A catalog business path can be semantically perfect — with stated
    entrepreneurial intent 'none' it must not surface at all."""
    from app.intelligence import candidates as cand_svc
    from app.models import Opportunity
    db.add(Opportunity(id="op_test_consult", title="Teaching Consulting Practice",
                       pathway_type="consulting", status="active",
                       preferred_features={"teaching": 1.0}, skill_gaps=["sales"]))
    db.flush()
    dims = {"teaching": {"estimate": 0.9, "confidence": 0.8, "variance": 0.0,
                         "evidence_count": 5, "pos_w": 2.5, "neg_w": 0.1}}
    s = ws_session(db, dims=dims)
    profile_none = {"entrepreneurial_intent": "none", "capabilities": []}
    without_intent = cand_svc._canonical_candidates(db, s, profile_none)
    assert not any(c["type"] == "business" for c in without_intent), \
        "no stated intent → business shapes are hard-blocked, whatever the fit"
    assert not any(c["origin"] == "canonical:op_test_consult" for c in without_intent)
    profile_active = {"entrepreneurial_intent": "active", "capabilities": []}
    got = cand_svc._canonical_candidates(db, s, profile_active)
    assert any(c["origin"] == "canonical:op_test_consult" for c in got), \
        "with stated intent the same perfectly-fitting path IS retrievable"


# ---- T8: canonical + generated pass the SAME normalization and ranking ----

def test_hybrid_retrieval_ranks_canonical_and_generated_together(db):
    from app.intelligence import pipeline
    from app.models import Opportunity
    db.add(Opportunity(id="op_test_ed", title="Learning Experience Designer",
                       pathway_type="career", status="active",
                       preferred_features={"teaching": 1.0, "planning": 0.5},
                       skill_gaps=["curriculum design", "assessment"],
                       ai_leverage_score=0.7, human_differentiation_score=0.8))
    db.flush()
    dims = {"teaching": {"estimate": 0.8, "confidence": 0.7, "variance": 0.0,
                         "evidence_count": 5, "pos_w": 2.2, "neg_w": 0.2},
            "planning": {"estimate": 0.6, "confidence": 0.6, "variance": 0.0,
                         "evidence_count": 4, "pos_w": 1.8, "neg_w": 0.3}}
    s = ws_session(db, journey_status="DISCOVER_WORKSPACE", dims=dims,
                   practical={"current_occupation_title": "teacher",
                              "professional": {"domain": "teaching",
                                               "industry": "education"}})
    out = pipeline.run(db, s)
    origins = {r["origin"] for r in out["recommendations"]}
    assert "generated" in origins, "generative discovery must remain"
    canonical = [r for r in out["recommendations"]
                 if r["origin"] == "canonical:op_test_ed"]
    assert canonical, "a well-supported catalog path must enter the same ranking"
    r = canonical[0]
    # same pipeline: scored breakdown, coverage, path, evidence state — no
    # separate privileged track
    assert r["scoreBreakdown"]["coverage"] and r["path"] and r["evidenceState"]
    assert 0 <= r["score"] <= 100


# ---- T10: HTTP → semantic evidence → human state (LLM completely off) ----

def test_http_free_text_reaches_state_semantically_without_llm(client, db):
    from app.models import DiscoverSession, InteractionInstance
    s = ws_session(db)
    inst = InteractionInstance(session_id=s.id, type="micro_reflection",
                               chapter="REFLECTION",
                               content={"headline": "What would you build?"},
                               public_content={"type": "micro_reflection",
                                               "headline": "What would you build?"})
    db.add(inst)
    db.flush()
    s.pending_instance_id = inst.id
    db.commit()
    res = client.post(f"/v1/discover/sessions/{s.id}/responses",
                      json={"interactionId": inst.id,
                            "response": {"text": AUTONOMY_TEXT}})
    assert res.status_code == 200
    db.expire_all()
    fresh = db.get(DiscoverSession, s.id)
    d = (fresh.dimensions or {}).get("autonomy")
    assert d and d["estimate"] > 0, \
        "free text must reach the latent state semantically with the LLM away"
    assert "semantic_inference+" in d["sources"], \
        "provenance must name the semantic path"
    assert d["confidence"] < 0.3, "a single semantic reading stays uncertain"
