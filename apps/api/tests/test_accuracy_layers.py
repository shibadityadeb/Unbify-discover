"""The accuracy overhaul: semantic similarity with lexical fallback, honest
salary and growth arithmetic, coverage-renormalized scoring, provenance-
tempered capabilities, and the deferred live sweep."""
from datetime import datetime, timedelta

import pytest


@pytest.fixture()
def db(client):
    from app.db import SessionLocal
    s = SessionLocal()
    yield s
    s.rollback()
    s.close()


# ---------------- semantic similarity ----------------

def test_embeddings_unavailable_in_tests_and_math_is_sound():
    from app.llm import embeddings as emb
    assert emb.available() is False
    assert emb.cosine([1.0, 0.0], [1.0, 0.0]) == 1.0
    assert emb.cosine([1.0, 0.0], [0.0, 1.0]) == 0.0
    assert emb.similarity([1.0, 0.0], [1.0, 0.0]) == 1.0
    assert emb.similarity(None, [1.0]) == 0.0
    # the calibration floor maps an unrelated-level cosine to ~0
    low = [1.0, 0.0]
    import math
    angle = math.acos(emb.COSINE_FLOOR)
    other = [math.cos(angle), math.sin(angle)]
    assert emb.similarity(low, other) < 0.01


def test_matcher_semantic_vectors_bridge_lexical_gaps():
    from app.intelligence import matcher
    # no shared token, no synonym entry — lexical alone scores 0
    lexical_only = matcher.overlap(["client service"], ["customer support"])
    assert lexical_only["overall"] == 0.0
    # with vectors the same pair matches — and nothing was hardcoded
    vectors = {"client service": [1.0, 0.0], "customer support": [0.97, 0.24]}
    semantic = matcher.overlap(["client service"], ["customer support"], vectors)
    assert semantic["overall"] > 0.8
    assert semantic["perCapability"][0]["matchedFrom"] == "client service"
    # vectors never LOWER a lexical match
    same = matcher.overlap(["python"], ["python"], {"python": [0.0, 1.0]})
    assert same["overall"] == 1.0


def test_candidate_postings_reach_semantic_clusters(db):
    from app.intelligence import market
    now = datetime.utcnow()
    items = [{"title": "Customer Support Representative", "organization": f"Sem{i}",
              "url": f"https://sem.example/{i}",
              "date_posted": (now - timedelta(days=4 + i)).strftime("%Y-%m-%d")}
             for i in range(3)]
    market.store_postings(db, items, "support roles", "*")
    key = market.cluster_key("Customer Support Representative")
    ours = lambda rows: {p.url for p in rows if (p.url or "").startswith("https://sem.example/")}
    # zero shared tokens: the lexical path cannot reach these postings
    without = market.candidate_postings(db, "Client Service Specialist",
                                        ["client service specialist"])
    assert ours(without) == set()
    with_sem = market.candidate_postings(db, "Client Service Specialist",
                                         ["client service specialist"],
                                         semantic_keys={key})
    assert len(ours(with_sem)) == 3


def test_distinct_clusters_expose_market_vocabulary(db):
    from app.intelligence import market
    market.store_postings(db, [{"title": "Prompt Engineer", "organization": "V1",
                                "url": "https://v.example/1"}], "prompting", "*")
    vocab = market.distinct_clusters(db)
    assert market.cluster_key("Prompt Engineer") in vocab


# ---------------- honest evidence arithmetic ----------------

def test_salary_median_never_mixes_currencies(db):
    from app.intelligence import market
    now = datetime.utcnow().strftime("%Y-%m-%d")
    items = [
        {"title": "Role A", "organization": "UsCo", "url": "https://s.example/1",
         "date_posted": now, "salary_min": 100000, "salary_max": 120000,
         "ai_salary_currency": "USD"},
        {"title": "Role B", "organization": "UsCo2", "url": "https://s.example/2",
         "date_posted": now, "salary_min": 140000, "salary_max": 160000,
         "ai_salary_currency": "USD"},
        {"title": "Role C", "organization": "InCo", "url": "https://s.example/3",
         "date_posted": now, "salary_min": 2000000, "salary_max": 3000000,
         "ai_salary_currency": "INR"},
        {"title": "Role D", "organization": "NoCur", "url": "https://s.example/4",
         "date_posted": now, "salary_min": 90000, "salary_max": 90000},
    ]
    market.store_postings(db, items, "salary mix", "*")
    postings = db.query(market.MarketPosting).filter_by(query="salary mix").all()
    s = market.salary_summary(postings)
    assert s["currency"] == "USD" and s["samples"] == 2
    assert 100000 <= s["median"] <= 160000          # never dragged by the INR figures
    assert "excluded" in (s["note"] or "")


def test_undated_postings_never_manufacture_growth(db):
    from app.intelligence import growth, market
    # five postings, none with a posted date — a fresh scrape, not a trend
    items = [{"title": "Undated Role", "organization": f"U{i}",
              "url": f"https://u.example/{i}"} for i in range(5)]
    market.store_postings(db, items, "undated sweep", "*")
    stats = market.query_stats(db, "undated sweep")
    assert stats["postings"] == 5 and stats["undatedPostings"] == 5
    cmp = growth.window_comparison(stats["windows"])
    for w in cmp.values():
        assert w["state"] == "insufficient", \
            "retrieval time must never be read as market growth"


# ---------------- provenance-tempered capabilities ----------------

def test_capability_provenance_tempers_inferred_confidence():
    from app.intelligence import profile as profile_svc
    xin = {"currentOccupationTitle": "carpenter", "currentStatus": "employed_good",
           "professional": {"activities": ["framing"]}, "facts": {},
           "situation": {}, "assets": [], "freeTextAnswers": ["I love framing houses"]}
    p = {"capabilities": [
        {"name": "framing", "type": "domain", "confidence": 0.8},
        {"name": "quantum computing", "type": "technical", "confidence": 0.8},
    ]}
    out = profile_svc._ground_capabilities(p, xin)
    stated = next(c for c in out["capabilities"] if c["name"] == "framing")
    inferred = next(c for c in out["capabilities"] if c["name"] == "quantum computing")
    assert stated["provenance"] == "stated" and stated["confidence"] == 0.8
    assert inferred["provenance"] == "inferred"
    assert inferred["confidence"] < 0.8


# ---------------- deferred live sweep ----------------

def test_request_path_defers_sweep_and_worker_completes_it(db, monkeypatch):
    """The request never blocks on the live market: it enqueues one deduped
    sweep job and answers from stored evidence; the job handler runs the
    queries and recomputes the cache."""
    from app.intelligence import market, pipeline, sweep
    from app.models import AnonymousIdentity, DiscoverSession, IntelligenceJob

    monkeypatch.setattr(market, "live_available", lambda db: (True, "ok"))
    searched = []

    def fake_search(db_, q, geography=None, budget_seconds=None):
        searched.append(q)
        return {"ok": True, "cached": False, "postings": 0}

    monkeypatch.setattr(market, "search", fake_search)

    anon = AnonymousIdentity()
    db.add(anon)
    db.flush()
    s = DiscoverSession(anon_id=anon.id, journey_status="DISCOVER_WORKSPACE",
                        dimensions={}, counters={},
                        practical_context={"current_occupation_title": "teacher",
                                           "professional": {"domain": "teaching"}})
    db.add(s)
    db.flush()

    out = pipeline.run(db, s)
    assert searched == [], "the request path must not run live queries inline"
    lm = out["meta"]["liveMarket"]
    assert lm["enabled"] and lm["state"] == "refreshing" and lm["jobId"]
    job = db.get(IntelligenceJob, lm["jobId"])
    assert job is not None and job.job_type == "live_market_sweep"
    assert job.scope["queries"], "the queued sweep must carry this profile's queries"
    assert len(job.scope_hash) <= 64, \
        "scope_hash must fit its VARCHAR(64) column — SQLite won't catch it, Postgres 500s"

    # a second request while the sweep is pending reuses the SAME job
    out2 = pipeline.run(db, s, force=True)
    assert out2["meta"]["liveMarket"]["jobId"] == job.id

    # the worker handler runs the queries and rebuilds the cache inline
    # (the recompute may consult them again; the real path TTL-caches that)
    meta = sweep.run_live_market_sweep(db, job)
    assert searched[:len(job.scope["queries"])] == job.scope["queries"]
    assert meta["recomputed"] is True
    fresh = pipeline._cached(db, s, out["meta"]["profileHash"])
    assert fresh is not None
    assert "runs" in fresh["meta"]["liveMarket"], \
        "the recomputed cache must carry the executed sweep, not a pending state"


def test_sweep_runner_never_starts_in_tests():
    from app.intelligence import sweep_runner
    assert sweep_runner.kick() is False
