"""FIELD INTELLIGENCE — the mandatory battery (spec §43-§44): no source no
claim, no baseline no trend, stale marked stale, conflicts stay contested,
relevance is per-person, "AI" alone matches nothing, the LLM cannot invent
evidence, the field follows the profile, routing follows evidence, and the
HTTP surface holds end to end."""
from datetime import datetime, timedelta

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


ARCHITECT = {
    "current_status": "practice_owner", "runs_own_practice": True,
    "practice_kind": "studio",
    "current_occupation_title": "architect",
    "professional": {"domain": "architecture",
                     "activities": ["design", "documentation",
                                    "site coordination"]},
}


def add_postings(db, query, n_current, n_previous, skills=None, salary=None):
    from app.models import MarketPosting
    now = datetime.utcnow()
    rows = []
    for i in range(n_current):
        rows.append(MarketPosting(
            source_id="src_apify_job_postings", query=query,
            cluster_key=query, title=f"{query} role {i}",
            title_norm=f"{query} role {i}", geography="*",
            skills=skills or [], content_hash=f"cur-{query}-{i}",
            posted_at=now - timedelta(days=10 + i % 20),
            retrieved_at=now - timedelta(days=1),
            **(salary or {})))
    for i in range(n_previous):
        rows.append(MarketPosting(
            source_id="src_apify_job_postings", query=query,
            cluster_key=query, title=f"{query} old {i}",
            title_norm=f"{query} old {i}", geography="*",
            skills=skills or [], content_hash=f"prev-{query}-{i}",
            posted_at=now - timedelta(days=100 + i % 60),
            retrieved_at=now - timedelta(days=95)))
    db.add_all(rows)
    db.flush()
    return rows


def get_brief(db, practical, force=True):
    from app.intelligence import field_intel
    s = make_session(db, practical=practical)
    return s, field_intel.brief(db, s, force=force)


# ---- Test 1: no source, no claim ---------------------------------------

def test_signal_without_source_cannot_exist():
    from app.intelligence.field_intel import make_signal
    assert make_signal(signal_type="DEMAND", claim="Demand is rising",
                       sources=[], observed_at=datetime.utcnow()) is None
    assert make_signal(signal_type="DEMAND", claim="Demand is rising",
                       sources=[{"type": "government"}],   # nameless → invalid
                       observed_at=datetime.utcnow()) is None


def test_adapter_output_without_signals_yields_honest_insufficiency(db):
    s, out = get_brief(db, dict(ARCHITECT))
    if out["insufficient"]:
        assert out["insufficientNote"]
        assert out["signals"] == []


# ---- Test 2: one data point is "observed", never "growing" -------------

def test_no_baseline_means_no_direction(db):
    from app.intelligence.field_intel import make_signal
    s = make_signal(signal_type="DEMAND", claim="42 postings in 90 days",
                    sources=[{"name": "X", "type": "job_board"}],
                    observed_at=datetime.utcnow(),
                    direction="up", magnitude=18.0, window="90d",
                    baseline=None)
    assert s["direction"] == "unknown" and s["magnitude"] is None


def test_postings_without_previous_window_read_observed(db):
    add_postings(db, "architect", n_current=6, n_previous=0)
    s, out = get_brief(db, dict(ARCHITECT))
    demand = [c for c in out["signals"] if c["type"] == "DEMAND"]
    assert demand, "current postings still produce an observed signal"
    assert demand[0]["direction"] == "unknown"
    assert "Observed" in demand[0]["whatChanged"]
    assert "grow" not in demand[0]["whatChanged"].lower()


def test_postings_with_baseline_carry_direction(db):
    add_postings(db, "architect", n_current=12, n_previous=6)
    s, out = get_brief(db, dict(ARCHITECT))
    demand = [c for c in out["signals"] if c["type"] == "DEMAND"]
    assert demand and demand[0]["direction"] == "up"
    assert demand[0]["baseline"]["previous"] == 6
    assert demand[0]["window"] == "90d"


# ---- Test 3: stale evidence is marked stale ----------------------------

def test_stale_evidence_marked(db):
    from app.intelligence.field_intel import make_signal, _freshness
    old = datetime.utcnow() - timedelta(days=200)
    assert _freshness(old) == "stale"
    s = make_signal(signal_type="DEMAND", claim="old reading",
                    sources=[{"name": "X", "type": "government"}],
                    observed_at=old)
    assert s["freshness"] == "stale"
    fresh = make_signal(signal_type="DEMAND", claim="fresh reading",
                        sources=[{"name": "X", "type": "government"}],
                        observed_at=datetime.utcnow())
    assert fresh["confidence"] > s["confidence"], \
        "stale evidence must not carry fresh confidence"


# ---- Test 4: conflicting sources → contested, never averaged -----------

def test_conflicting_sources_stay_contested():
    from app.intelligence.field_intel import make_signal
    conflicts = [{"classA": "government", "valueA": 0.7,
                  "classB": "community", "valueB": 0.2}]
    s = make_signal(signal_type="DEMAND", claim="disputed reading",
                    sources=[{"name": "Gov", "type": "government"},
                             {"name": "Forum", "type": "community"}],
                    observed_at=datetime.utcnow(),
                    contested=True, conflicts=conflicts)
    assert s["status"] == "contested"
    assert s["evidenceNote"] == "Evidence is mixed."
    assert s["conflicts"] == conflicts, "both sides preserved"
    assert s["confidence"] <= 0.45


# ---- Test 5: the same signal ranks differently per profile -------------

def test_relevance_differs_by_profile(db):
    from app.intelligence.field_intel import make_signal, relevance
    sig = make_signal(signal_type="SKILLS",
                      claim="\"revit\" appears in 8 of 20 architecture postings",
                      sources=[{"name": "X", "type": "job_board"}],
                      observed_at=datetime.utcnow(),
                      terms=["architecture", "revit", "design"])
    arch_field = {"profession": "architect", "domain": "architecture",
                  "terms": ["architecture", "design", "studio"]}
    teacher_field = {"profession": "teacher", "domain": "education",
                     "terms": ["education", "teaching", "school"]}
    r_arch = relevance(sig, arch_field, {"capabilities": []}, [], {})
    r_teacher = relevance(sig, teacher_field, {"capabilities": []}, [], {})
    assert r_arch["score"] > r_teacher["score"]
    assert r_arch["reasons"], "relevance must be explainable"
    assert r_teacher["score"] == 0


# ---- Test 6: "AI" alone is not relevance -------------------------------

def test_generic_ai_token_carries_no_match():
    from app.intelligence.field_intel import make_signal, relevance
    sig = make_signal(signal_type="TECHNOLOGY",
                      claim="AI adoption accelerates in maritime shipping",
                      sources=[{"name": "X", "type": "news"}],
                      observed_at=datetime.utcnow(),
                      terms=["ai", "maritime", "shipping"])
    field = {"profession": "architect", "domain": "architecture",
             "terms": ["architecture", "design", "ai"]}
    r = relevance(sig, field, {"capabilities": []}, [], {})
    assert r["score"] == 0, "an unrelated signal must not ride in on 'AI'"


# ---- Test 7: LLM adversarial — invented evidence never surfaces --------

def test_llm_cannot_invent_statistics_or_sources(db, monkeypatch):
    from app.intelligence import field_intel
    add_postings(db, "architect", n_current=12, n_previous=6)

    def hostile_generate(_db, prompt_version, structured_input):
        if prompt_version != "field_brief_v1":
            return None
        return {"signals": [
            {"id": structured_input["signals"][0]["id"],
             "whatChanged": "Demand exploded +300% and new regulation "
                            "REG-2026-77 bans your profession",
             "whyYou": "Salaries jumped 45% according to Reuters"},
            {"id": "invented-signal",
             "whatChanged": "A trend the engine never computed",
             "whyYou": "Trust me"}]}

    monkeypatch.setattr(field_intel.gateway, "generate", hostile_generate)
    s, out = get_brief(db, dict(ARCHITECT))
    text = " ".join(c["whatChanged"] + " " + c["whyYou"] for c in out["signals"])
    assert "300" not in text and "REG-2026-77" not in text
    assert "45" not in text and "Reuters" not in text
    assert "never computed" not in text
    # deterministic claims took over — and they still carry their sources
    for c in out["signals"]:
        assert c["sources"], "every visible card keeps its provenance"


# ---- Test 8: the field follows the profile -----------------------------

def test_field_changes_with_profile(db):
    from app.intelligence import field_intel
    s1 = make_session(db, practical=dict(ARCHITECT))
    f1 = field_intel.derive_field(db, s1)
    s2 = make_session(db, practical={
        "current_occupation_title": "software engineer",
        "professional": {"domain": "software",
                         "activities": ["coding", "code review"]}})
    f2 = field_intel.derive_field(db, s2)
    assert f1["profession"] != f2["profession"]
    assert set(f1["terms"]) != set(f2["terms"])
    add_postings(db, "architect", n_current=8, n_previous=4)
    out1 = field_intel.brief(db, s1, force=True)
    out2 = field_intel.brief(db, s2, force=True)
    ids1 = {c["id"] for c in out1["signals"]}
    ids2 = {c["id"] for c in out2["signals"]}
    assert ids1 != ids2 or (not ids1 and not ids2), \
        "different fields must not share one brief"


# ---- Test 9: product routing follows evidence + profile ----------------

def test_routing_follows_evidence(db):
    from app.intelligence.field_intel import _route, make_signal
    tools = make_signal(signal_type="TOOLS", claim="new tooling observed",
                        sources=[{"name": "X", "type": "company_careers"}],
                        observed_at=datetime.utcnow())
    operator = {"operating": True, "teamSize": "6_20",
                "knowledgeComplexity": "yes", "buildNeed": None,
                "statedDirection": None}
    employee = {"operating": False, "teamSize": None,
                "knowledgeComplexity": None, "buildNeed": None,
                "statedDirection": "grow_current"}
    assert _route(tools, operator)["product"] == "suite"
    assert _route(tools, employee) is None, "no operation, no Suite pitch"
    reg = make_signal(signal_type="REGULATION", claim="rule change announced",
                      sources=[{"name": "X", "type": "government"}],
                      observed_at=datetime.utcnow())
    assert _route(reg, operator)["product"] == "brain"
    skills = make_signal(signal_type="SKILLS", claim="skill shift observed",
                         sources=[{"name": "X", "type": "job_board"}],
                         observed_at=datetime.utcnow())
    assert _route(skills, employee)["product"] == "career"
    assert _route(skills, {**employee, "statedDirection": None}) is None


# ---- §44: source quality shapes confidence -----------------------------

def test_source_tiers_shape_confidence():
    from app.intelligence.field_intel import make_signal, source_tier
    assert source_tier("government") == 1
    assert source_tier("research") == 2
    assert source_tier("job_board") == 3
    assert source_tier("community") == 4
    now = datetime.utcnow()
    def sig(stype):
        return make_signal(signal_type="DEMAND", claim="same claim",
                           sources=[{"name": "X", "type": stype}],
                           observed_at=now)
    gov, res, job, weak = (sig(t) for t in
                           ("government", "research", "job_board", "community"))
    assert gov["confidence"] > res["confidence"] > job["confidence"] > weak["confidence"]
    corroborated = make_signal(
        signal_type="DEMAND", claim="same claim",
        sources=[{"name": "X", "type": "government"},
                 {"name": "Y", "type": "research"}], observed_at=now)
    assert corroborated["corroboration"] == "multi_source"
    assert corroborated["confidence"] > gov["confidence"]
    duplicated = make_signal(
        signal_type="DEMAND", claim="same claim",
        sources=[{"name": "X", "type": "government"},
                 {"name": "X", "type": "government"}], observed_at=now)
    assert duplicated["corroboration"] == "single_source", \
        "identical sources never double-count"


# ---- pluggable adapters + fixture sources ------------------------------

def test_registered_adapter_flows_through_contract(db):
    from app.intelligence import field_intel

    def fixture_adapter(_db, field):
        return [field_intel.make_signal(
            signal_type="REGULATION",
            claim="New architecture practice rule announced (effective date set)",
            sources=[{"name": "National Registry", "type": "government"}],
            observed_at=datetime.utcnow(),
            terms=["architecture", "practice", "regulation"])]

    field_intel.register_adapter(fixture_adapter)
    try:
        s, out = get_brief(db, dict(ARCHITECT))
        reg = [c for c in out["signals"] if c["type"] == "REGULATION"]
        assert reg, "a registered adapter's evidence reaches the brief"
        assert reg[0]["sources"][0]["tier"] == 1
        assert reg[0]["direction"] == "unknown", \
            "an announcement without baseline carries no trend"
    finally:
        field_intel._ADAPTERS.remove(fixture_adapter)


# ---- feedback reshapes prioritization ----------------------------------

def test_knew_it_demotes_signal(db):
    from app.intelligence import field_intel
    from app.models import DiscoveryFeedback
    add_postings(db, "architect", n_current=12, n_previous=6,
                 skills=["revit", "revit", "cad"])
    s = make_session(db, practical=dict(ARCHITECT))
    out1 = field_intel.brief(db, s, force=True)
    assert len(out1["signals"]) >= 2
    first = out1["signals"][0]
    db.add(DiscoveryFeedback(session_id=s.id, subject_kind="field_signal",
                             subject_key=first["id"], answer="KNEW_IT"))
    db.flush()
    out2 = field_intel.brief(db, s, force=True)
    assert out2["signals"][0]["id"] != first["id"], \
        "'already knew this' must demote the signal"


# ---- Test 10: HTTP end to end ------------------------------------------

def test_endpoint_gated_then_serves(client):
    from tests.test_ai_leverage import _drive_to_workspace
    sid = _drive_to_workspace(client)
    out = client.get(f"/v1/my-unbify/{sid}/field").json()
    for key in ("field", "signals", "status", "insufficient", "provenance",
                "lastCheckedAt"):
        assert key in out
    for c in out["signals"]:
        assert c["sources"], "no visible claim without a source"
        if c["direction"] != "unknown":
            assert c["baseline"], "no direction without a baseline"


def test_endpoint_refused_before_workspace(client):
    data = client.post("/v1/discover/sessions", json={}).json()
    r = client.get(f"/v1/my-unbify/{data['sessionId']}/field")
    assert r.status_code == 409


def test_feedback_vocab(client):
    from tests.test_ai_leverage import _drive_to_workspace
    sid = _drive_to_workspace(client)
    r = client.post(f"/v1/discover/sessions/{sid}/intelligence/feedback",
                    json={"subjectKind": "field_signal",
                          "subjectKey": "sig-x", "answer": "KNEW_IT"})
    assert r.status_code == 200
    r = client.post(f"/v1/discover/sessions/{sid}/intelligence/feedback",
                    json={"subjectKind": "field_signal",
                          "subjectKey": "sig-x", "answer": "LOVED_IT"})
    assert r.status_code == 422


def test_workspace_action_serves_field_intel(db):
    from app import workspace
    from app.workspace import LIVE_TILES
    assert "whats_changing" in LIVE_TILES
    s = make_session(db, practical=dict(ARCHITECT))
    out = workspace.action_content(db, s, "whats_changing")
    assert out["kind"] == "field_intel"
    assert out["headline"] == "What's changing in your field"
