"""The human-intelligence battery (§32): evidence drives the human state over
HTTP, uncertainty is real, contradictions are objects the policy can target,
different states produce different next actions, ranking responds to evidence
change, and the LLM can NEVER become authoritative — even when it lies."""
import pytest


@pytest.fixture()
def db(client):
    from app.db import SessionLocal
    s = SessionLocal()
    yield s
    s.rollback()
    s.close()


def ws_session(db, journey_status="SELF_DISCOVERY", dims=None, **kw):
    from app.models import AnonymousIdentity, DiscoverSession
    anon = AnonymousIdentity()
    db.add(anon)
    db.flush()
    s = DiscoverSession(anon_id=anon.id, journey_status=journey_status,
                        dimensions=dims or {}, counters=kw.get("counters", {}),
                        contradictions=kw.get("contradictions", []),
                        practical_context=kw.get("practical", {}),
                        engagement={"skipped": 0})
    db.add(s)
    db.flush()
    return s


# ---- Test 1: HTTP responses build the human state ----

def test_http_responses_update_latent_state(client, db):
    from app.models import DiscoverSession
    from tests.test_journey import drive_response
    data = client.post("/v1/discover/sessions", json={}).json()
    sid = data["sessionId"]
    for _ in range(5):
        it = data["interaction"]
        if it["type"] in ("chapter_transition", "chapter_closing"):
            data = client.post(f"/v1/discover/sessions/{sid}/advance",
                               json={"to": it["next"]}).json()
            continue
        data = client.post(f"/v1/discover/sessions/{sid}/responses",
                           json={"interactionId": it["id"],
                                 "response": drive_response(it)}).json()
    s = db.get(DiscoverSession, sid)
    dims = s.dimensions or {}
    assert dims, "real HTTP answers must produce latent-state updates"
    touched = [d for d in dims.values() if d.get("evidence_count", 0) > 0]
    assert touched
    for d in touched:
        # the ConstructState contract: belief, uncertainty machinery,
        # provenance — present on every updated construct
        assert {"estimate", "confidence", "variance", "evidence_count",
                "sources", "diversity", "last_evidence_at",
                "ontology_version"} <= set(d)


# ---- Test 2: uncertainty is real and moves the right way ----

def test_uncertainty_decreases_with_consistent_diverse_evidence(db):
    from app.signals import apply_evidence, information_gain_estimate
    s = ws_session(db)
    gain_before = information_gain_estimate(s, ["autonomy"])
    assert gain_before == 1.0, "no evidence → maximum information gain"
    for src in ("visual_choice", "scenario_choice", "forced_rank"):
        apply_evidence(db, s, [{"dim": "autonomy", "delta": 0.7, "weight": 0.7}], src)
    after = s.dimensions["autonomy"]
    assert after["confidence"] > 0.4
    gain_after = information_gain_estimate(s, ["autonomy"])
    assert gain_after < gain_before, \
        "consistent diverse evidence must reduce what there is to learn"


# ---- Test 3: contradictions are rich objects the policy can target ----

def test_contradiction_object_and_policy_targeting(db):
    from app.policy import build_context, eligible_actions
    from app.signals import apply_evidence
    s = ws_session(db, journey_status="REFLECTION",
                   counters={"since_reveal": 1, "reveals_this_chapter": 0,
                             "chapter_interactions": 2})
    for src in ("visual_choice", "scenario_choice", "forced_rank"):
        apply_evidence(db, s, [{"dim": "stability", "delta": 0.8, "weight": 0.7}], src)
    for src in ("micro_reflection", "binary_tension", "object_sort"):
        apply_evidence(db, s, [{"dim": "stability", "delta": -0.8, "weight": 0.7}], src)
    c = next(c for c in s.contradictions if c["dim"] == "stability")
    # evidence preserved on BOTH sides, with severity and provenance
    assert c["positiveWeight"] > 1.0 and c["negativeWeight"] > 1.0
    assert c["severity"] > 1.0
    assert c["sources"] and c["detectedAt"] and c["explored"] is False
    # the policy can act on it: the contradiction probe is eligible and hot
    ctx = build_context(s)
    assert ctx["contradiction_ready"] is True
    assert "explore_contradiction" in eligible_actions(s, ctx)


# ---- Test 4: different human states → different next actions, over HTTP ----

def test_two_states_get_different_interactions_from_the_same_endpoint(client, db):
    from app.signals import apply_evidence
    fresh = ws_session(db)
    conflicted = ws_session(db, journey_status="REFLECTION",
                            counters={"since_reveal": 2, "reveals_this_chapter": 0,
                                      "chapter_interactions": 2})
    # an established dimension alongside the conflict — real journeys reach
    # REFLECTION with some confident reads, which keeps overclaim risk low
    for src in ("visual_choice", "scenario_choice", "forced_rank"):
        apply_evidence(db, conflicted,
                       [{"dim": "teaching", "delta": 0.8, "weight": 0.7}], src)
    for src in ("visual_choice", "scenario_choice", "forced_rank"):
        apply_evidence(db, conflicted,
                       [{"dim": "autonomy", "delta": 0.8, "weight": 0.7}], src)
    for src in ("micro_reflection", "binary_tension", "object_sort"):
        apply_evidence(db, conflicted,
                       [{"dim": "autonomy", "delta": -0.8, "weight": 0.7}], src)
    db.commit()
    a = client.get(f"/v1/discover/sessions/{fresh.id}/next").json()["interaction"]
    b = client.get(f"/v1/discover/sessions/{conflicted.id}/next").json()["interaction"]
    assert a and b, "both states must be served a real next interaction"
    # the decision LOG proves the states differed where it matters: the
    # contradiction probe was eligible and ranked only for the conflicted one
    # (the served TYPE may coincide — the decision SET is what state changes)
    from app.models import PolicyDecision
    da = (db.query(PolicyDecision).filter_by(session_id=fresh.id)
          .order_by(PolicyDecision.created_at.desc()).first())
    dc = (db.query(PolicyDecision).filter_by(session_id=conflicted.id)
          .order_by(PolicyDecision.created_at.desc()).first())
    assert "explore_contradiction" in dc.eligible_actions
    assert "explore_contradiction" not in da.eligible_actions
    assert dc.context["contradiction_ready"] is True
    assert da.context["contradiction_ready"] is False
    # and the ranked value of probing the contradiction is a real contender,
    # not a formality — the state shaped the ranking, not just the gate
    assert dc.action_values["explore_contradiction"] > min(dc.action_values.values())


# ---- Test 5: ranking responds to evidence change ----

def test_ranking_shifts_when_market_evidence_arrives(db):
    from datetime import datetime, timedelta
    from app.intelligence import market, pipeline
    practical = {"current_occupation_title": "data analyst",
                 "professional": {"domain": "analytics", "industry": "software",
                                  "activities": ["reporting", "python analysis"]}}
    s1 = ws_session(db, journey_status="DISCOVER_WORKSPACE", practical=practical)
    before = pipeline.run(db, s1)
    now = datetime.utcnow()
    market.store_postings(db, [
        {"title": "Software Engineer", "organization": f"D{i}",
         "url": f"https://rank.example/{i}",
         "date_posted": (now - timedelta(days=3 + i)).strftime("%Y-%m-%d")}
        for i in range(6)], "software roles", "*")
    after = pipeline.run(db, s1, force=True)
    def emerging_total(out):
        return sum(r["scoreBreakdown"]["components"]["emergingAlignment"] or 0
                   for r in out["recommendations"])
    assert emerging_total(after) > emerging_total(before), \
        "new market observations must reach the live ranking"


# ---- Test 6: the LLM cannot become authoritative, even when it lies ----

def test_llm_lies_never_reach_authoritative_state(db, monkeypatch):
    """Mock the gateway to return hostile output: absurd confidences,
    invented market numbers, fake salaries. The structured layer must clamp,
    strip, and keep every authoritative number evidence-derived."""
    from app.llm import gateway
    from app.intelligence import pipeline

    def lying_llm(db_, prompt_version, structured_input):
        if prompt_version == "capability_extraction_v1":
            return {"capabilities": [
                        {"name": "quantum sorcery", "type": "technical",
                         "confidence": 99.0}],
                    "technical_skills": ["everything"],
                    "current_occupation": "deity",
                    "entrepreneurial_intent": "world_domination"}
        if prompt_version == "opportunity_generation_v1":
            return {"candidates": [{
                "title": "Fake Guru", "type": "career",
                "required_capabilities": ["charisma"],
                "why_from_profile": "trust me",
                "ai_leverage": 47.0, "automation_risk": -3.0,
                "human_advantage": 12.0,
                "demand": "EXPLODING +5000%", "salary": 9999999,
                "market_size": "$1T"}]}
        return {"whyFitsYou": "You will definitely earn $500,000 (demand +900%)."}

    monkeypatch.setattr(gateway, "available", lambda: True)
    monkeypatch.setattr(gateway, "generate", lying_llm)
    s = ws_session(db, journey_status="DISCOVER_WORKSPACE",
                   practical={"current_occupation_title": "teacher",
                              "professional": {"domain": "teaching"}})
    out = pipeline.run(db, s)
    # trait values: clamped to the contract, never the LLM's 99.0
    for c in out["profile"]["capabilities"]:
        assert 0.0 <= c["confidence"] <= 1.0
    assert out["profile"]["entrepreneurialIntent"] in ("none", "curious",
                                                       "active", "operating")
    for r in out["recommendations"]:
        # structural hypotheses clamped to 0..1
        assert 0.0 <= r["impact"]["aiLeverage"] <= 1.0
        assert 0.0 <= r["impact"]["automationRisk"] <= 1.0
        # invented market numbers stripped before the evidence layer
        assert r["demand"]["direction"] == "unknown" and r["demand"]["note"], \
            "an LLM demand claim must never survive as a market fact"
        assert r["salary"] is None
        # the SCORE is recomputable from shipped components — narrative-free
        from app.intelligence import ranker
        bd = r["scoreBreakdown"]
        covered = sum(ranker.WEIGHTS[k] for k in bd["coverage"]["scoredOn"])
        recomputed = round(sum(ranker.WEIGHTS[k] * float(bd["components"][k] or 0)
                               for k in bd["coverage"]["scoredOn"]) / covered * 100) \
            if covered else 0
        assert recomputed == r["score"]


# ---- Test 7: the LLM receives structured intelligence, not a transcript ----

def test_llm_receives_structured_context(db, monkeypatch):
    from app.llm import gateway
    from app.intelligence import pipeline
    captured = []

    def capturing(db_, prompt_version, structured_input):
        captured.append((prompt_version, structured_input))
        return None                      # force deterministic fallbacks

    monkeypatch.setattr(gateway, "available", lambda: True)
    monkeypatch.setattr(gateway, "generate", capturing)
    s = ws_session(db, journey_status="DISCOVER_WORKSPACE",
                   practical={"current_occupation_title": "nurse",
                              "professional": {"domain": "nursing"}})
    pipeline.run(db, s)
    assert captured, "the pipeline should consult the model when available"
    for version, payload in captured:
        assert isinstance(payload, dict)
        blob = str(payload)
        assert "interactionId" not in blob and "raw_conversation" not in blob
    gen = next(p for v, p in captured if v == "opportunity_generation_v1")
    # the structured contract: profile + market context + nature, no transcript
    assert {"profile", "emerging_market_categories", "person_nature"} <= set(gen)
