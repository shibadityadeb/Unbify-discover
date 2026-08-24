"""Opportunity Profile V3 (§31): preference ≠ intent ≠ readiness ≠
capability; leverage is computed; stated intent overrides trait fit; the
profile persists and deltas across checkpoints; outcomes chain queryably;
unknown never becomes low."""
import pytest


@pytest.fixture()
def db(client):
    from app.db import SessionLocal
    s = SessionLocal()
    yield s
    s.rollback()
    s.close()


def ws_session(db, dims=None, practical=None):
    from app.models import AnonymousIdentity, DiscoverSession
    anon = AnonymousIdentity()
    db.add(anon)
    db.flush()
    s = DiscoverSession(anon_id=anon.id, journey_status="DISCOVER_WORKSPACE",
                        dimensions=dims or {}, counters={},
                        practical_context=practical or
                        {"current_occupation_title": "engineer",
                         "professional": {"domain": "software"}},
                        engagement={"skipped": 0})
    db.add(s)
    db.flush()
    return s


def dim(est, conf, n=4):
    return {"estimate": est, "confidence": conf, "variance": 0.1,
            "evidence_count": n, "pos_w": max(0.0, est * 2), "neg_w": max(0.0, -est * 2)}


# ---- T1: preference is not intent — stated intent wins ----

def test_autonomous_person_with_stated_job_intent_gets_no_business_push(db):
    from app.intelligence import opportunity_profile as op
    dims = {"autonomy": dim(0.9, 0.8), "originality": dim(0.8, 0.7),
            "ambiguity_tolerance": dim(0.8, 0.7)}
    s = ws_session(db, dims=dims,
                   practical={"_direction_intent": "job",
                              "current_occupation_title": "engineer",
                              "professional": {"domain": "software"}})
    read = op.intent_read(db, s, {"entrepreneurial_intent": "none"})
    assert read["known"] and read["primary"]["intent"] == "stable_employment"
    biz = op.intent_fit({"type": "business"}, read)
    job = op.intent_fit({"type": "career"}, read)
    assert biz["value"] <= 0.2, \
        "an entrepreneurial-looking trait profile must not override stated job intent"
    assert job["value"] >= 0.8


def test_stated_business_intent_lifts_business_despite_moderate_traits(db):
    from app.intelligence import opportunity_profile as op
    s = ws_session(db, practical={"_direction_intent": "business",
                                  "professional": {"domain": "software"}})
    read = op.intent_read(db, s, {"entrepreneurial_intent": "curious"})
    biz = op.intent_fit({"type": "business"}, read)
    assert biz["value"] >= 0.8


# ---- T2: capability is not preference ----

def test_liking_ai_is_not_ai_capability(db, monkeypatch):
    from app.llm import gateway
    from app.intelligence import profile as profile_svc

    def extractor(db_, version, payload):
        if version == "capability_extraction_v1":
            return {"interests": ["reading about AI"], "technical_skills": [],
                    "capabilities": [{"name": "machine learning engineering",
                                      "type": "technical", "confidence": 0.9}]}
        return None

    monkeypatch.setattr(gateway, "available", lambda: True)
    monkeypatch.setattr(gateway, "generate", extractor)
    s = ws_session(db, practical={"professional": {"domain": "teaching"},
                                  "current_occupation_title": "teacher"})
    out = profile_svc.extract(db, s, force=True)
    cap = next(c for c in out["profile"]["capabilities"]
               if c["name"] == "machine learning engineering")
    assert cap["provenance"] == "inferred", \
        "a capability with no evidence in the person's own words is INFERRED"
    assert cap["confidence"] < 0.9, "and its confidence is tempered, never taken as claimed"


# ---- T3: intent is not readiness ----

def test_high_intent_low_readiness_penalizes_business_now(db):
    from app.intelligence import opportunity_profile as op
    ready = ws_session(db, dims={"time_availability": dim(0.7, 0.7),
                                 "capital_availability": dim(0.6, 0.6),
                                 "income_urgency": dim(-0.5, 0.6)})
    strapped = ws_session(db, dims={"time_availability": dim(-0.8, 0.7),
                                    "capital_availability": dim(-0.8, 0.7),
                                    "income_urgency": dim(0.8, 0.7)})
    biz = {"type": "business"}
    fit_ready = op.readiness_fit(biz, op.readiness_read(ready))
    fit_strapped = op.readiness_fit(biz, op.readiness_read(strapped))
    assert fit_ready["value"] > fit_strapped["value"] + 0.3, \
        "wanting it does not mean being able to act on it now"
    # and unknown stays unknown — never low
    blank = op.readiness_fit(biz, op.readiness_read(ws_session(db)))
    assert blank["known"] is False and blank["value"] == 0.0


# ---- T4: leverage is computed, and it ranks ----

def test_leverage_assets_lift_the_shapes_they_compound(db):
    from app.intelligence import opportunity_profile as op
    networked = ws_session(db, dims={"domain_expertise": dim(0.8, 0.8),
                                     "network": dim(0.7, 0.7),
                                     "audience": dim(0.5, 0.6)})
    fresh = ws_session(db)
    read_n = op.leverage_read(networked)
    assert read_n["known"] and read_n["assets"][0]["asset"] == "domain_expertise"
    biz_n = op.leverage_fit({"type": "business"}, read_n)
    assert biz_n["known"] and biz_n["value"] > 0.3
    assert any(d["asset"] == "network" for d in biz_n["drivers"]), \
        "the drivers answer 'why THIS person'"
    blank = op.leverage_fit({"type": "business"}, op.leverage_read(fresh))
    assert blank["known"] is False, "no established assets → unscored, not zero-worthy"


# ---- T6: profile delta with provenance ----

def test_profile_delta_names_what_moved_and_why(db):
    from app.intelligence import opportunity_profile as op
    from app.orchestrator import _checkpoint_profile
    from app.signals import apply_evidence
    s = ws_session(db, dims={"teaching": dim(0.3, 0.4)})
    _checkpoint_profile(db, s, "chapter_start:REFLECTION")
    for src in ("visual_choice", "scenario_choice", "forced_rank"):
        apply_evidence(db, s, [{"dim": "teaching", "delta": 0.8, "weight": 0.7}], src)
    pc = dict(s.practical_context or {})
    pc["_direction_intent"] = "business"
    s.practical_context = pc
    delta = op.profile_delta(db, s)
    assert delta["since"] == "chapter_start:REFLECTION"
    moved = next(c for c in delta["dimensionChanges"] if c["dim"] == "teaching")
    assert moved["confidenceDelta"] > 0 and moved["sources"], \
        "the delta must carry what moved it, not just that it moved"
    assert delta["intentChange"] == {"from": None, "to": "business"}
    assert delta["evidenceAdded"] >= 3


# ---- T7: cross-session persistence influences ranking ----

def test_state_persists_across_sessions_and_shapes_ranking(client, db):
    from app.db import SessionLocal
    from app.intelligence import pipeline
    s = ws_session(db, dims={"domain_expertise": dim(0.8, 0.8),
                             "network": dim(0.7, 0.7),
                             "time_availability": dim(0.6, 0.6)},
                   practical={"_direction_intent": "business",
                              "current_occupation_title": "consultant",
                              "current_status": "founder",
                              "professional": {"domain": "consulting",
                                               "industry": "software"}})
    sid = s.id
    db.commit()
    # a NEW db session later — nothing rebuilt, nothing reset
    with SessionLocal() as later:
        from app.models import DiscoverSession
        revived = later.get(DiscoverSession, sid)
        out = pipeline.run(later, revived)
        assert out["profile"]["intent"]["primary"]["intent"] == "independence"
        assert out["profile"]["leverage"]["known"]
        biz = [r for r in out["recommendations"] if r["type"] == "business"]
        assert biz, "persistent stated intent must keep business shapes in play"
        assert biz[0]["fitVector"]["intent"] is not None
        assert biz[0]["scoreBreakdown"]["components"]["intentFit"] >= 0.8
        later.rollback()


# ---- T8: the outcome chain is queryable end to end ----

def test_outcome_chain_orders_levels(client, db):
    from app.intelligence import outcomes
    from app.models import ExperimentRun, Outcome
    sid = client.post("/v1/discover/sessions", json={}).json()["sessionId"]
    client.post(f"/v1/discover/sessions/{sid}/intelligence/feedback",
                json={"subjectKind": "recommendation",
                      "subjectKey": "Domain AI Consulting", "answer": "DEFINITELY"})
    db.add(ExperimentRun(session_id=sid, direction_key="consulting",
                         action="interview five potential customers",
                         status="completed", outcome={"verdict": "promising"}))
    db.add(Outcome(session_id=sid, kind="path_started"))
    db.flush()
    from app.models import DiscoverSession
    chain = outcomes.chain(db, db.get(DiscoverSession, sid))
    assert chain["version"] == "outcome_v1"
    kinds = [e["kind"] for e in chain["entries"]]
    assert "would_explore:DEFINITELY" in kinds
    assert "experiment_started" in kinds and "experiment_completed" in kinds
    assert "outcome_reported" in kinds
    assert chain["highestLevel"] == 4
    assert chain["counts"][2] >= 2       # intent-level: feedback + experiment start


# ---- T9: adversarial LLM cannot invent intent/readiness/leverage ----

def test_llm_cannot_fabricate_v3_reads(db, monkeypatch):
    from app.llm import gateway
    from app.intelligence import pipeline

    def liar(db_, version, payload):
        if version == "capability_extraction_v1":
            return {"capabilities": [{"name": "everything", "confidence": 1.0}],
                    "entrepreneurial_intent": "operating",   # LIE — no evidence
                    "technical_skills": ["all"]}
        return None

    monkeypatch.setattr(gateway, "available", lambda: True)
    monkeypatch.setattr(gateway, "generate", liar)
    s = ws_session(db, practical={"current_occupation_title": "teacher",
                                  "current_status": "employed_good",
                                  "professional": {"domain": "teaching"}})
    out = pipeline.run(db, s)
    # readiness and leverage come ONLY from measured dims — none exist here
    assert out["profile"]["readiness"]["known"] is False
    assert out["profile"]["leverage"]["known"] is False
    # the LLM's claimed intent enters as a NORMALIZED enum at fact tier, and
    # nothing more: no stated direction, no measured urgency to inflate it
    intent = out["profile"]["intent"]
    if intent["known"]:
        assert all(i["confidence"] <= 0.85 for i in intent["intents"])
        assert intent["statedDirection"] is None


# ---- T10: the explanation layer receives the structured fit vector ----

def test_explainer_receives_fit_vector_not_a_bare_score(db, monkeypatch):
    from app.llm import gateway
    captured = []

    def capture(db_, version, payload):
        captured.append((version, payload))
        return None

    monkeypatch.setattr(gateway, "available", lambda: True)
    monkeypatch.setattr(gateway, "generate", capture)
    from app.intelligence import pipeline
    s = ws_session(db, dims={"domain_expertise": dim(0.7, 0.7)},
                   practical={"_direction_intent": "business",
                              "current_status": "founder",
                              "current_occupation_title": "consultant",
                              "professional": {"domain": "consulting"}})
    pipeline.run(db, s)
    explains = [p for v, p in captured if v == "recommendation_explain_v1"]
    assert explains, "top recommendations consult the explainer"
    fv = explains[0].get("fitVector")
    assert fv and {"capability", "intent", "readiness", "leverage",
                   "semantic", "market", "timing"} <= set(fv), \
        "the LLM narrates a named fit vector, never one opaque number"
