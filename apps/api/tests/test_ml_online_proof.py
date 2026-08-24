"""Proof that online ML is ONLINE — through the HTTP API, not by importing
policy.py. A live request must execute the promoted policy, log its version,
feature contract and true propensity; switching the registry must switch the
live policy; rollback must restore the previous one; and the policy must see
the context CHANGE as evidence accumulates."""
import numpy as np
import pytest


@pytest.fixture()
def db(client):
    from app.db import SessionLocal
    s = SessionLocal()
    yield s
    s.rollback()
    s.close()


def make_artifact():
    from app.policy import ACTION_CATALOG
    keys = ["evidence", "since_reveal", "chapter_interactions"]
    d = len(keys) + 1
    return {"algorithm": "linucb", "feature_keys": keys, "alpha": 0.8,
            "exploration": 0.05,
            "A_inv": {a: np.eye(d).tolist() for a in ACTION_CATALOG},
            "b": {a: [0.1] * d for a in ACTION_CATALOG}}


def promote(db, version):
    """Registry rows must be COMMITTED — API requests use their own session."""
    from app.models import ModelRegistryEntry
    entry = ModelRegistryEntry(name="journey_linucb", family="policy",
                               version=version, artifact_uri=f"registry:{version}",
                               feature_version="ctx_numeric_v1",
                               state="production", artifact=make_artifact())
    db.add(entry)
    db.commit()
    return entry


def test_promoted_policy_decides_live_http_requests_and_rolls_back(client, db):
    from app import policy_loader
    from app.models import PolicyDecision
    from tests.test_journey import drive_response

    v1 = promote(db, "online_v1")
    policy_loader.refresh(db, force=True)
    try:
        data = client.post("/v1/discover/sessions", json={}).json()
        sid = data["sessionId"]
        for _ in range(4):
            it = data["interaction"]
            if it["type"] in ("chapter_transition", "chapter_closing"):
                data = client.post(f"/v1/discover/sessions/{sid}/advance",
                                   json={"to": it["next"]}).json()
                continue
            data = client.post(f"/v1/discover/sessions/{sid}/responses",
                               json={"interactionId": it["id"],
                                     "response": drive_response(it)}).json()
        decisions = (db.query(PolicyDecision).filter_by(session_id=sid)
                     .order_by(PolicyDecision.created_at.asc()).all())
        assert decisions, "live HTTP requests must produce policy decisions"
        for d in decisions:
            assert d.policy_version == "journey_linucb:online_v1", \
                "the PROMOTED policy must be the one deciding live requests"
            assert d.feature_version == "ctx_numeric_v1"
            assert 0 < d.propensity <= 1
            assert d.chosen_action in d.eligible_actions
        # §23: the policy sees the context CHANGE as evidence accumulates
        assert decisions[-1].context["evidence"] > decisions[0].context["evidence"]

        # registry switch: promote B, refresh, next live decision uses B
        v2 = promote(db, "online_v2")
        policy_loader.refresh(db, force=True)
        it = data["interaction"]
        if it["type"] in ("chapter_transition", "chapter_closing"):
            data = client.post(f"/v1/discover/sessions/{sid}/advance",
                               json={"to": it["next"]}).json()
            it = data["interaction"]
        client.post(f"/v1/discover/sessions/{sid}/responses",
                    json={"interactionId": it["id"], "response": drive_response(it)})
        latest = (db.query(PolicyDecision).filter_by(session_id=sid)
                  .order_by(PolicyDecision.created_at.desc()).first())
        db.refresh(latest)
        assert latest.policy_version == "journey_linucb:online_v2"

        # rollback: retire B → A decides the very next live request
        v2.state = "retired"
        db.commit()
        policy_loader.refresh(db, force=True)
        assert policy_loader.active(db).version == "journey_linucb:online_v1"
    finally:
        # committed registry rows must not leak into other tests
        from app.models import ModelRegistryEntry
        (db.query(ModelRegistryEntry)
         .filter(ModelRegistryEntry.version.in_(["online_v1", "online_v2"]))
         .update({"state": "retired"}, synchronize_session=False))
        db.commit()
        policy_loader.refresh(db, force=True)


def test_status_endpoint_reports_live_intelligence(client, db):
    from app import policy_loader
    policy_loader.refresh(db, force=True)
    res = client.get("/v1/internal/intelligence/status")
    assert res.status_code == 200
    s = res.json()
    assert s["online_intelligence"] is True
    assert s["policy_type"] in ("linucb", "rule_baseline")
    assert s["fallback_available"] is True
    assert s["signal_version"] == "sig_v2"
    assert s["ontology_version"] == "dims_v1"
    # no model internals, no user data
    assert "A_inv" not in str(s) and "dimensions" not in s
