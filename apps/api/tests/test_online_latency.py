"""§33 — the mathematical intelligence must be lightweight. Measures each
online stage and enforces generous ceilings (CI machines vary); the printed
report is the per-stage latency budget."""
import time

import pytest


@pytest.fixture()
def db(client):
    from app.db import SessionLocal
    s = SessionLocal()
    yield s
    s.rollback()
    s.close()


def test_online_intelligence_stage_latencies(db, capsys):
    from app.models import AnonymousIdentity, DiscoverSession
    from app.policy import RuleBasedExperiencePolicy, build_context, eligible_actions
    from app.signals import apply_evidence
    from app.intelligence import pipeline

    anon = AnonymousIdentity()
    db.add(anon)
    db.flush()
    s = DiscoverSession(anon_id=anon.id, journey_status="DISCOVER_WORKSPACE",
                        dimensions={}, counters={}, engagement={"skipped": 0},
                        practical_context={"current_occupation_title": "teacher",
                                           "professional": {"domain": "teaching"}})
    db.add(s)
    db.flush()

    timings = {}

    t0 = time.perf_counter()
    for src in ("visual_choice", "scenario_choice", "forced_rank"):
        apply_evidence(db, s, [{"dim": "autonomy", "delta": 0.6, "weight": 0.6},
                               {"dim": "teaching", "delta": 0.5, "weight": 0.5}], src)
    timings["evidence_update_x3_ms"] = (time.perf_counter() - t0) * 1000

    from app import semantics
    t0 = time.perf_counter()
    semantics.score_text(db, "I want to set my own hours and decide the approach")
    timings["semantic_scoring_ms"] = (time.perf_counter() - t0) * 1000

    t0 = time.perf_counter()
    ctx = build_context(s)
    timings["context_build_ms"] = (time.perf_counter() - t0) * 1000

    t0 = time.perf_counter()
    eligible = eligible_actions(s, ctx)
    RuleBasedExperiencePolicy(exploration=0.0).choose_action(ctx, eligible)
    timings["policy_choose_ms"] = (time.perf_counter() - t0) * 1000

    t0 = time.perf_counter()
    pipeline.run(db, s)                       # full compute (no cache yet)
    timings["opportunity_ranking_compute_ms"] = (time.perf_counter() - t0) * 1000

    t0 = time.perf_counter()
    pipeline.run(db, s)                       # cache hit
    timings["opportunity_ranking_cached_ms"] = (time.perf_counter() - t0) * 1000

    print("\nONLINE LATENCY REPORT:",
          {k: round(v, 1) for k, v in timings.items()})

    # generous ceilings — these catch regressions of an order of magnitude,
    # not CI jitter. The mathematical layer must stay far below one LLM call.
    assert timings["evidence_update_x3_ms"] < 300
    assert timings["semantic_scoring_ms"] < 200
    assert timings["context_build_ms"] < 150
    assert timings["policy_choose_ms"] < 50
    assert timings["opportunity_ranking_compute_ms"] < 5000
    assert timings["opportunity_ranking_cached_ms"] < 200
