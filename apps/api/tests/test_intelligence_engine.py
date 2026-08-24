"""The intelligence-engine upgrade: the model registry actually drives the
production decision path (load → use → shadow → rollback → baseline), and
the signal engine discounts repeated evidence in favor of diverse evidence."""
import random

import numpy as np
import pytest


@pytest.fixture()
def db(client):
    from app.db import SessionLocal
    s = SessionLocal()
    yield s
    s.rollback()
    s.close()


def make_session(db):
    from app.models import AnonymousIdentity, DiscoverSession
    anon = AnonymousIdentity()
    db.add(anon)
    db.flush()
    s = DiscoverSession(anon_id=anon.id, journey_status="SELF_DISCOVERY",
                        dimensions={}, counters={}, practical_context={},
                        engagement={"skipped": 0})
    db.add(s)
    db.flush()
    return s


def make_artifact(actions=("show_visual_choice", "show_scenario"),
                  keys=("evidence", "since_reveal")):
    d = len(keys) + 1
    return {"algorithm": "linucb", "feature_keys": list(keys), "alpha": 0.8,
            "exploration": 0.05,
            "A_inv": {a: np.eye(d).tolist() for a in actions},
            "b": {a: ([1.0] + [0.0] * (d - 1) if a == actions[0]
                      else [0.0] * d) for a in actions}}


def register(db, state, artifact, version="v1"):
    from app.models import ModelRegistryEntry
    entry = ModelRegistryEntry(name="journey_linucb", family="policy",
                               version=version, artifact_uri=f"registry:{version}",
                               feature_version="ctx_numeric_v1",
                               state=state, artifact=artifact)
    db.add(entry)
    db.flush()
    return entry


# ---------------- sig_v2: evidence diversity ----------------

def test_repeated_evidence_is_not_independent(db):
    """Five echoes of one source must build less confidence than five
    agreeing signals from different sources (spec: repeated identical
    evidence is discounted; diversity is what confidence is made of)."""
    from app.signals import apply_evidence
    s_rep, s_div = make_session(db), make_session(db)
    for _ in range(5):
        apply_evidence(db, s_rep, [{"dim": "autonomy", "delta": 0.8, "weight": 0.6}],
                       "visual_choice")
    for src in ("visual_choice", "scenario_choice", "forced_rank",
                "micro_reflection", "binary_tension"):
        apply_evidence(db, s_div, [{"dim": "autonomy", "delta": 0.8, "weight": 0.6}],
                       src)
    rep, div = s_rep.dimensions["autonomy"], s_div.dimensions["autonomy"]
    assert div["confidence"] > rep["confidence"]
    assert div["diversity"] > rep["diversity"]
    assert rep["evidence_count"] == div["evidence_count"] == 5
    # provenance: the state says which taxonomy wrote it and what fed it
    assert rep["ontology_version"] == "dims_v1"
    assert rep["sources"] == {"visual_choice+": 5}
    assert rep["last_evidence_at"]


def test_correction_outweighs_weak_inference(db):
    """A person saying 'that's not me' must beat accumulated weak inference."""
    from app.signals import apply_evidence
    s = make_session(db)
    for _ in range(3):
        apply_evidence(db, s, [{"dim": "leadership", "delta": 0.4, "weight": 0.3}],
                       "micro_reflection")
    assert s.dimensions["leadership"]["estimate"] > 0
    apply_evidence(db, s, [{"dim": "leadership", "delta": -0.6, "weight": 1.4}],
                   "calibration_correction")
    assert s.dimensions["leadership"]["estimate"] < 0, \
        "explicit correction must flip weakly-inferred belief"


# ---------------- serving bandit guardrails ----------------

def test_serving_bandit_valid_propensities_and_guardrails():
    from app.policy_bandit import IncompatibleArtifact, ServingBanditPolicy
    art = make_artifact()
    p = ServingBanditPolicy(art, "journey_linucb:v1", rng=random.Random(3))
    ctx = {"evidence": 4, "since_reveal": 2}
    eligible = ["show_visual_choice", "show_scenario"]
    action, prop, scores = p.choose_action(ctx, eligible)
    assert action in eligible and 0 < prop <= 1
    assert set(scores) == set(eligible)
    # test env: exploration forced off — deterministic like the baseline
    assert p.exploration == 0.0
    a2, _, _ = p.choose_action(ctx, eligible)
    assert a2 == action
    # incompatibility never half-loads
    with pytest.raises(IncompatibleArtifact):
        ServingBanditPolicy({"algorithm": "mystery"}, "x")
    with pytest.raises(IncompatibleArtifact):
        bad = make_artifact()
        bad["A_inv"]["show_scenario"] = [[1.0]]        # wrong shape
        ServingBanditPolicy(bad, "x")
    # exploration guardrail: a promoted artifact never explores wilder than the cap
    from app.policy_bandit import MAX_EXPLORATION
    wild = make_artifact()
    wild["exploration"] = 0.9
    import app.config as cfg
    assert ServingBanditPolicy(wild, "x").exploration <= MAX_EXPLORATION


# ---------------- registry → production → rollback ----------------

def test_registry_drives_production_and_rollback_restores(db):
    """The acceptance path: promoted policy is LOADED and USED by the live
    decision engine; retiring it restores the previous production policy;
    with none left, the deterministic baseline stands."""
    from app import policy_loader
    from app.policy import RuleBasedExperiencePolicy, build_context, decide, eligible_actions

    # no promoted policy → baseline
    policy_loader.refresh(db, force=True)
    assert isinstance(policy_loader.active(db), RuleBasedExperiencePolicy)

    old = register(db, "production", make_artifact(), version="v1")
    new = register(db, "production", make_artifact(
        actions=("show_visual_choice", "show_scenario", "show_spectrum")), version="v2")
    policy_loader.refresh(db, force=True)
    active = policy_loader.active(db)
    assert active.version == "journey_linucb:v2", "newest production row must win"

    # the promoted policy actually decides, and the decision log proves it
    s = make_session(db)
    decision = decide(db, s, active)
    assert decision.policy_version == "journey_linucb:v2"
    assert decision.chosen_action in decision.eligible_actions
    assert 0 < decision.propensity <= 1

    # ROLLBACK = retire the newest; the previous production row takes over
    new.state = "retired"
    db.flush()
    policy_loader.refresh(db, force=True)
    assert policy_loader.active(db).version == "journey_linucb:v1"

    # retire that too → baseline, always available
    old.state = "retired"
    db.flush()
    policy_loader.refresh(db, force=True)
    assert isinstance(policy_loader.active(db), RuleBasedExperiencePolicy)


def test_malformed_promoted_artifact_degrades_to_baseline(db):
    from app import policy_loader
    from app.policy import RuleBasedExperiencePolicy
    register(db, "production", {"algorithm": "linucb", "feature_keys": ["x"],
                                "A_inv": {"a": "garbage"}, "b": {}}, version="bad")
    policy_loader.refresh(db, force=True)
    assert isinstance(policy_loader.active(db), RuleBasedExperiencePolicy), \
        "a bad artifact must degrade to baseline, never take the journey down"


def test_shadow_policy_logs_but_never_decides(db):
    from app import policy_loader
    from app.models import ShadowPrediction
    from app.policy import build_context, eligible_actions
    entry = register(db, "shadow", make_artifact(), version="sh1")
    policy_loader.refresh(db, force=True)
    s = make_session(db)
    ctx = build_context(s)
    eligible = eligible_actions(s, ctx)
    policy_loader.record_shadow(db, s.id, ctx, eligible, production_action=eligible[0])
    row = db.query(ShadowPrediction).filter_by(session_id=s.id).first()
    assert row is not None and row.model_id == entry.id
    assert row.shadow_value["action"] in eligible
    assert "agrees" in row.shadow_value
    assert row.production_value["action"] == eligible[0]


# ---------------- offline trainer produces loadable candidates ----------------

def test_trainer_artifact_roundtrips_into_serving(tmp_path):
    import json
    import sys
    from pathlib import Path
    ML = Path(__file__).resolve().parents[3] / "ml"
    sys.path.insert(0, str(ML))
    from training.train_bandit import fit
    from app.policy_bandit import ServingBanditPolicy

    rows = [{"context": {"evidence": i % 7, "fatigued": i % 3 == 0},
             "eligible": ["a", "b"], "action": "a" if i % 4 else "b",
             "propensity": 0.9 if i % 4 else 0.1,
             "reward_components": {"completed": 0.8 if i % 4 else 0.2,
                                   "calibration": 0.8 if i % 4 else 0.2}}
            for i in range(60)]
    ds = tmp_path / "bandit_test.jsonl"
    with ds.open("w") as f:
        f.write(json.dumps({"_meta": {"dataset_version": "test"}}) + "\n")
        for r in rows:
            f.write(json.dumps(r) + "\n")
    out = fit(ds)
    assert out["metrics"]["dr_value"] is not None
    p = ServingBanditPolicy(out["artifact"], "journey_linucb:test")
    action, prop, _ = p.choose_action({"evidence": 3, "fatigued": False}, ["a", "b"])
    assert action in ("a", "b") and 0 < prop <= 1
