"""The four founding-spec pillars added on top of the discovery engine:
the UNBIFY Edge (§8), five possible futures (§9), artifact feedback (§15),
and the privacy-safe share card (§17)."""
from datetime import datetime, timedelta

import pytest


@pytest.fixture()
def db(client):
    from app.db import SessionLocal
    s = SessionLocal()
    yield s
    s.rollback()
    s.close()


def make_ws_session(db, dims=None, practical=None):
    from app.models import AnonymousIdentity, DiscoverSession
    anon = AnonymousIdentity()
    db.add(anon)
    db.flush()
    s = DiscoverSession(anon_id=anon.id, journey_status="DISCOVER_WORKSPACE",
                        dimensions=dims or {}, counters={},
                        practical_context=practical or {
                            "current_occupation_title": "nurse",
                            "professional": {"domain": "nursing", "industry": "healthcare",
                                             "activities": ["patient care", "triage"]}})
    db.add(s)
    db.flush()
    return s


RICH_DIMS = {
    "systems_thinking": {"estimate": 0.7, "confidence": 0.7, "variance": 0.1,
                         "evidence_count": 5, "pos_w": 2.0, "neg_w": 0.2},
    "teaching": {"estimate": 0.6, "confidence": 0.65, "variance": 0.1,
                 "evidence_count": 4, "pos_w": 1.8, "neg_w": 0.3},
    "autonomy": {"estimate": 0.5, "confidence": 0.6, "variance": 0.1,
                 "evidence_count": 3, "pos_w": 1.5, "neg_w": 0.4},
}


# ---------------- the UNBIFY Edge ----------------

def test_edge_is_evidence_backed_and_honest(db):
    from app.intelligence import edge
    s = make_ws_session(db, dims=RICH_DIMS)
    out = edge.derive(db, s)
    assert out["name"], "the Edge must be named"
    assert out["basis"] == "deterministic_fallback"      # no LLM in tests
    assert out["confidence"]["label"] in ("HIGH", "MODERATE", "LOW")
    assert out["confidence"]["basis"], "confidence must say what it stands on"
    # the repeated pattern cites real evidence counts from the journey
    core = out["corePattern"]["signal"]
    assert core and core["count"] >= 3
    assert any(e["kind"] == "journey_signal" for e in out["evidence"])
    # with no stored postings, rarity says so instead of pretending
    rarity = out["unusualCombination"]["rarity"]
    assert rarity["state"] == "insufficient" and rarity["note"]
    # cached against the profile hash
    again = edge.derive(db, s)
    assert again["cache"]["hit"] is True


def test_edge_thin_journey_degrades_honestly(db):
    from app.intelligence import edge
    s = make_ws_session(db, dims={})
    out = edge.derive(db, s)
    assert out["confidence"]["label"] == "LOW"
    assert out["corePattern"]["signal"] is None
    assert out["corePattern"]["note"], "a missing pattern must be named, not faked"


def test_combination_rarity_is_measured_from_postings(db):
    from app.intelligence import edge, market
    now = datetime.utcnow()
    items = []
    for i in range(40):
        both = i < 4                       # only 4 postings ask for both parts
        title = ("Clinical Educator (patient care + teaching)" if both
                 else "Patient Care Assistant")
        items.append({"title": title, "organization": f"H{i}",
                      "url": f"https://rare.example/{i}",
                      "date_posted": (now - timedelta(days=i % 60)).strftime("%Y-%m-%d")})
    market.store_postings(db, items, "care roles", "*")
    r = edge._combination_rarity(db, ["patient care", "teaching"])
    assert r["state"] == "ok"
    assert r["postingsMentioningAll"] == 4
    assert r["togetherSharePct"] == round(4 / r["postingsMentioningAny"] * 100, 1)


def test_share_card_is_privacy_safe(db):
    from app.intelligence import edge
    s = make_ws_session(db, dims=RICH_DIMS)
    card = edge.share_card(edge.derive(db, s))
    assert set(card) == {"kind", "name", "line", "invite"}
    blob = str(card).lower()
    for private in ("evidence", "confidence", "dimension", "demand", "postings"):
        assert private not in blob


# ---------------- five possible futures ----------------

def test_path_classification_is_deterministic():
    from app.intelligence.pipeline import _path
    assert _path("business", 0.9, 0.9) == "entrepreneurial"
    assert _path("skill", 0.9, 0.9) == "curiosity"
    assert _path("career", 0.6, 0.8) == "leverage"
    assert _path("career", 0.6, 0.3) == "evolution"
    assert _path("career", 0.2, 0.8) == "adventure"


def test_recommendations_carry_paths_and_futures_map(db):
    from app.intelligence import pipeline
    s = make_ws_session(db, dims=RICH_DIMS,
                        practical={"current_occupation_title": "psychiatrist",
                                   "current_status": "employed_stale",
                                   "commercial_evidence": True,
                                   "independent_projects": True,
                                   "professional": {"domain": "psychiatry",
                                                    "industry": "healthcare",
                                                    "activities": ["clinical assessment"]}})
    out = pipeline.run(db, s)
    valid = {"evolution", "leverage", "adventure", "entrepreneurial", "curiosity"}
    for r in out["recommendations"]:
        assert r["path"] in valid
    assert out["futures"], "the futures map must ship"
    assert len(out["futures"]) >= 2, "never generate only one kind of future"
    for path, titles in out["futures"].items():
        assert path in valid and titles


# ---------------- artifact feedback ----------------

def test_feedback_is_recorded_as_evidence(client, db):
    from app.models import DiscoveryFeedback, EvidenceItem
    sid = client.post("/v1/discover/sessions", json={}).json()["sessionId"]
    res = client.post(f"/v1/discover/sessions/{sid}/intelligence/feedback",
                      json={"subjectKind": "recommendation",
                            "subjectKey": "Clinical AI Implementation Specialist",
                            "answer": "DEFINITELY"})
    assert res.status_code == 200
    row = db.query(DiscoveryFeedback).filter_by(session_id=sid).first()
    assert row and row.answer == "DEFINITELY"
    ev = (db.query(EvidenceItem)
          .filter_by(session_id=sid, kind="feedback").first())
    assert ev is not None, "explicit feedback must enter the evidence ledger"

    bad = client.post(f"/v1/discover/sessions/{sid}/intelligence/feedback",
                      json={"subjectKind": "edge", "subjectKey": "x",
                            "answer": "DEFINITELY"})   # wrong vocabulary for edge
    assert bad.status_code == 422


def test_edge_endpoint_gated_until_story_completes(client):
    sid = client.post("/v1/discover/sessions", json={}).json()["sessionId"]
    res = client.get(f"/v1/discover/sessions/{sid}/intelligence/edge")
    assert res.status_code == 409
