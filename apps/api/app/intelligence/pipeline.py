"""The orchestrator: questionnaire → capability profile → candidate discovery
→ live + official market evidence → skill overlap → AI impact → deterministic
ranking → explanation. Cached per session against the profile hash, recomputed
when answers change or market evidence goes stale."""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from ..llm import embeddings as emb
from ..models import DiscoverSession, DiscoveryCache
from . import candidates as cand_svc
from . import current_world as world_svc
from . import disposition as disposition_svc
from . import spaces as spaces_svc
from . import evidence as evidence_svc
from . import opportunity_profile as oprof
from . import explain as explain_svc
from . import impact as impact_svc
from . import market
from . import matcher
from . import profile as profile_svc
from . import queries as query_svc
from . import ranker

RECOMMENDATION_TTL_HOURS = 24
MAX_LIVE_QUERIES = 6          # cost control: per recompute, not per page view
# calibrated embedding similarity (0..1 after the cosine floor) at which a
# stored cluster counts as the same category as a candidate title
SEMANTIC_MATCH = 0.55


def _semantic_context(db: Session, user_caps: list[str], candidates: list[dict],
                      emerging: list[dict], geography: str) -> tuple[dict | None, dict]:
    """One batched embedding call covering every string similarity will
    compare this recompute: capabilities on both sides, candidate titles and
    search terms, emerging canonical titles, and the live market's own title
    vocabulary. Returns (vectors|None, {cluster_key: sample title})."""
    clusters = market.distinct_clusters(db, geography)
    texts = list(user_caps) + [c["canonicalTitle"] for c in emerging] \
        + list(clusters.values())
    for c in candidates:
        texts.append(c["title"])
        texts.extend(c.get("requiredCapabilities") or [])
        texts.extend(c.get("searchTerms") or [])
    vectors = emb.embed_map(db, texts)
    return vectors, clusters


def _semantic_fit_context(db: Session, profile: dict, nature: list[dict],
                          candidates: list[dict]):
    """Vectors for the person↔opportunity semantic surfaces (V2). One extra
    batched call covering the person texts; candidate texts are already in
    the main batch's cache, so this is cheap. None when embeddings are off."""
    from .. import semantics
    person = semantics.person_texts(profile, nature)
    texts = list(person)
    for c in candidates:
        texts.extend(semantics.opportunity_texts(c))
    return person, emb.embed_map(db, texts)


def _semantic_keys(title: str, vectors: dict | None,
                   clusters: dict[str, str]) -> set[str]:
    """Cluster keys whose sample title is semantically the candidate's title."""
    if not vectors or not vectors.get(title):
        return set()
    tvec = vectors[title]
    return {key for key, sample in clusters.items()
            if emb.similarity(tvec, vectors.get(sample)) >= SEMANTIC_MATCH}


def _path(rec_type: str, overlap: float, ai_leverage: float,
          relationship: str | None = None, preserving: bool = False) -> str:
    """Five possible futures (spec §9) — a deterministic reading of shape,
    never a prediction. V4: continuity is MEASURED, not proxied — a candidate
    inside the person's own domain, for a person keeping that domain, is the
    EVOLUTION path whatever its AI leverage or business shape; the leverage
    path never pre-empts a continuity the person actually asked for. Business
    shapes are entrepreneurial; skill candidates are curiosity-led; strong
    overlap + strong AI leverage is LEVERAGE (existing expertise × AI);
    strong overlap alone is EVOLUTION; weak overlap is ADVENTURE."""
    if preserving and relationship == "within_current_domain":
        return "evolution"
    if rec_type == "business":
        return "entrepreneurial"
    if rec_type == "skill":
        return "curiosity"
    if relationship == "within_current_domain" and overlap >= 0.45:
        return "evolution"
    if overlap >= 0.45 and ai_leverage >= 0.65:
        return "leverage"
    if overlap >= 0.45:
        return "evolution"
    return "adventure"


def _cached(db: Session, session: DiscoverSession, h: str) -> dict | None:
    row = (db.query(DiscoveryCache)
           .filter_by(session_id=session.id, kind="recommendations", profile_hash=h)
           .order_by(DiscoveryCache.created_at.desc()).first())
    if not row:
        return None
    age_h = (datetime.utcnow() - row.created_at).total_seconds() / 3600
    if age_h > RECOMMENDATION_TTL_HOURS:
        return None
    payload = dict(row.payload)
    payload["cache"] = {"hit": True, "ageHours": round(age_h, 1)}
    return payload


def run(db: Session, session: DiscoverSession, force: bool = False,
        sweep: str = "defer") -> dict:
    """sweep="defer" (request path): never call the live market inline —
    enqueue a sweep job, answer now from stored + official evidence, and let
    the recompute after the sweep replace the cache. sweep="inline" (worker
    path): run the queries here."""
    prof_payload = profile_svc.extract(db, session)
    h = prof_payload["profileHash"]
    if not force:
        hit = _cached(db, session, h)
        if hit:
            return hit

    profile = prof_payload["profile"]
    # emerging categories are discovered from stored postings BEFORE candidate
    # generation, so recommendations can sit at the intersection of this
    # profile and what the market is already naming — not only mirror the
    # profile back at itself
    emerging = market.emerging_clusters(db)
    # the journey's human-state analysis: how this person actually works,
    # read once and applied to generation, ranking, and explanation
    nature = disposition_svc.read(session)
    # V4: the world the person already operates in — profession, ownership,
    # continuity, direction — read once, given to generation, retrieval,
    # ranking and the futures map
    world = world_svc.read(session, profile)
    gen = cand_svc.generate(db, session, prof_payload, emerging, nature, world)
    geography = (profile.get("location") or "").strip() or "*"
    qs = query_svc.generate(profile, gen["candidates"], geography, world)

    # live market sweep: inline only in the worker, bounded by query count
    # AND wall clock; the request path defers it to a job instead of hanging
    import time as _time
    live_runs = []
    sweep_job_id = None
    live_ok, live_why = market.live_available(db)
    if live_ok and sweep == "inline":
        sweep_deadline = _time.monotonic() + 75
        for q in qs["queries"][:MAX_LIVE_QUERIES]:
            if _time.monotonic() >= sweep_deadline:
                live_runs.append({"query": q, "ok": False, "skipped": True,
                                  "why": "sweep time budget exhausted"})
                continue
            live_runs.append({"query": q, **market.search(db, q, geography)})
    elif live_ok:
        from ..world import jobs as job_queue
        from . import sweep_runner
        import hashlib as _hashlib
        # scope_hash column is VARCHAR(64): the raw "sweep:{session}:{hash}"
        # form is 71 chars and overflowed it in production (SQLite tests
        # enforce no length, so only Postgres saw the 500) — hash it down
        # while keeping the same dedupe identity
        job = job_queue.enqueue(
            db, "live_market_sweep",
            {"sessionId": session.id, "geography": geography,
             "queries": qs["queries"][:MAX_LIVE_QUERIES], "profileHash": h},
            scope_hash="sweep:" + _hashlib.sha256(
                f"{session.id}:{h}".encode()).hexdigest()[:40])
        sweep_job_id = job.id
        sweep_runner.kick()

    user_caps = profile_svc.capability_names(profile)
    vectors, cluster_vocab = _semantic_context(db, user_caps, gen["candidates"],
                                               emerging, geography)
    from .. import semantics
    person_surface, fit_vectors = _semantic_fit_context(db, profile, nature,
                                                        gen["candidates"])
    # V3: the three decision reads — what they're trying to do, whether they
    # can act now, what they already hold — computed once per recompute
    intent = oprof.intent_read(db, session, profile)
    readiness = oprof.readiness_read(session)
    leverage = oprof.leverage_read(session)
    preserving = world["continuity"]["preference"] in (
        "preserve_current_profession", "mostly_preserve")
    # V5 STAGE 1 — space selection + eligibility, BEFORE any scoring. An
    # ineligible candidate never reaches the ranker, so no downstream factor
    # (semantic fit, AI leverage, demand) can rescue it. Rejections are
    # recorded, not hidden: the payload says what was excluded and why.
    space_selection = spaces_svc.select(world)
    rejected = []
    recs = []
    for c in gen["candidates"]:
        # where this candidate sits relative to the person's current world —
        # attached BEFORE the fits so intent can read it
        rel = world_svc.relationship(c, world)
        c["domainRelationship"] = rel
        gate = spaces_svc.eligibility(c, rel, world)
        if not gate["eligible"]:
            rejected.append({"title": c["title"], "shape": c.get("shape"),
                             "domainRelationship": rel, "reason": gate["reason"]})
            continue
        cw_fit = world_svc.fit(c, world, rel)
        match = matcher.overlap(user_caps, c["requiredCapabilities"], vectors)
        impact_read = impact_svc.analyze(db, c)
        official = evidence_svc.official_evidence(db, c["title"])
        cand_queries = (c.get("searchTerms") or [])[:3] or [c["title"].lower()]
        live = evidence_svc.live_evidence(
            db, c["title"], cand_queries, geography,
            semantic_keys=_semantic_keys(c["title"], vectors, cluster_vocab))
        demand = evidence_svc.demand_summary(official, live)
        demand["officialGrowthPcts"] = [
            float(str(e["value"]).strip("+%")) for e in official["entries"]
            if e.get("metric") == "employment growth projection"
            and str(e.get("value", "")).strip("+%").replace(".", "", 1).isdigit()]
        emg = market.cluster_alignment(c["title"], c.get("searchTerms"), emerging,
                                       vectors)
        disp = disposition_svc.fit(c, nature)
        sem_fit = semantics.semantic_fit(fit_vectors, person_surface,
                                         semantics.opportunity_texts(c))
        i_fit = oprof.intent_fit(c, intent)
        r_fit = oprof.readiness_fit(c, readiness)
        l_fit = oprof.leverage_fit(c, leverage)
        comps = ranker.components(match, impact_read, demand, live, emg, disp,
                                  sem_fit, i_fit, r_fit, l_fit, cw_fit)
        scored = ranker.score(comps)
        evidence_entries = official["entries"] + live["entries"]
        rec = {
            "title": c["title"], "type": c["type"],
            "origin": c.get("origin", "generated"),
            "shape": c.get("shape"),
            "domainRelationship": rel,
            # which opportunity space this belongs to — the radar's primary
            # space is decided by the selector, never by raw score
            "space": spaces_svc.space_of(rel),
            # the hard guardrail (spec §22): an explicit wish to keep the
            # profession means a new-domain candidate can never outrank a
            # within-domain one, whatever its score says
            "continuityConflict": world_svc.switch_conflict(rel, world),
            "path": _path(c["type"], float(match.get("overall") or 0),
                          float(impact_read.get("aiLeverage") or 0),
                          rel, preserving),
            "whyFromProfile": c["whyFromProfile"],
            "steps": c.get("steps") or [],
            "score": scored["score"],
            "scoreBreakdown": scored,
            "skillOverlap": match,
            "impact": impact_read,
            "demand": {k: v for k, v in demand.items() if k != "officialGrowthPcts"},
            "salary": live.get("salary"),
            "dispositionFit": ({"value": disp["value"], "drivers": disp["drivers"]}
                               if disp["known"] else None),
            # the §38 fit VECTOR — never one opaque number: "excellent
            # long-term, not realistic right now" must stay expressible
            "fitVector": {
                "capability": comps["skillOverlap"],
                "preference": comps["dispositionFit"] if comps["dispositionKnown"] else None,
                "intent": i_fit["value"] if i_fit["known"] else None,
                "readiness": r_fit["value"] if r_fit["known"] else None,
                "leverage": ({"value": l_fit["value"], "drivers": l_fit["drivers"]}
                             if l_fit["known"] else None),
                "semantic": comps["semanticFit"] if comps["semanticKnown"] else None,
                "market": comps["marketDemand"] if comps["marketDemandKnown"] else None,
                "timing": comps["emergingAlignment"] if comps["emergingKnown"] else None,
            },
            "emergingField": ({"cluster": emg["cluster"],
                               "alignment": emg["alignment"],
                               "postings": emg["postings"],
                               "companies": emg["companies"]}
                              if emg["cluster"] and emg["alignment"] > 0 else None),
            "evidence": evidence_entries,
            "evidenceState": evidence_svc.confidence_state(official, live),
        }
        recs.append(rec)

    # V5 ordering: the space the selector weighted highest leads, whatever
    # raw scores say — a new-world card can never outrank the primary space
    # for a person who is staying (spec §36/§39). Within a space, score
    # decides; conflicted recs still sink. A candidate whose space is
    # unassessed (unknown world) rides on score alone at neutral weight.
    sw = space_selection["weights"]
    recs.sort(key=lambda r: (-(sw.get(r["space"], max(sw.values()))),
                             r["continuityConflict"], -r["score"]))
    # model-written explanations only for the top of the list — the fallback
    # composition covers the tail, and a page must not wait on a dozen calls.
    # The five calls run CONCURRENTLY: serially they were five full model
    # round-trips back to back (up to ~90s worst case) — the single largest
    # wall-clock cost of a first radar open, and a direct cause of gateway
    # runtime timeouts. Each thread gets its own short-lived session purely
    # for LLMCall cost logging; the shared request session is never touched
    # off-thread.
    from ..llm import gateway as _gateway
    top = recs[:5]
    if len(top) > 1 and _gateway.available():
        from concurrent.futures import ThreadPoolExecutor
        from ..db import SessionLocal as _SessionLocal

        def _explain_one(rec):
            s = _SessionLocal()
            try:
                out = explain_svc.explain(s, rec, nature)
                s.commit()
                return out
            except Exception:
                s.rollback()
                return explain_svc._fallback(rec)
            finally:
                s.close()

        with ThreadPoolExecutor(max_workers=len(top)) as ex:
            for rec, explanation in zip(top, ex.map(_explain_one, top)):
                rec["explanation"] = explanation
    else:
        for rec in top:
            rec["explanation"] = explain_svc.explain(db, rec, nature)
    for rec in recs[5:]:
        rec["explanation"] = explain_svc._fallback(rec)
    payload = {
        "profile": {
            "capabilities": profile.get("capabilities", []),
            "currentOccupation": profile.get("current_occupation"),
            "industries": profile.get("industry", []),
            "location": profile.get("location"),
            "entrepreneurialIntent": profile.get("entrepreneurial_intent"),
            "aiOnYourWork": {
                "augments": profile.get("ai_augments", []),
                "automates": profile.get("ai_automates", []),
                "humanEssential": profile.get("human_essential", []),
            },
            "natureRead": [{"phrase": d["phrase"], "family": d["family"]}
                           for d in nature[:8]],
            # V3 decision reads, shipped with their confidence and provenance
            "intent": intent,
            "readiness": readiness,
            "leverage": leverage,
            # V4: the world this person already operates in — identity,
            # continuity preference, and change direction, with provenance
            "currentWorld": world,
            "basis": prof_payload["basis"],
        },
        "recommendations": recs,
        # V5: the two questions, answered separately. The radar's primary
        # space holds the strongest moves from the position the person
        # already occupies; exploration holds futures — visible, labeled,
        # never competing with the primary space on raw score. The backend
        # is the source of truth for these categories (spec §13).
        "spaces": {s: [r["title"] for r in recs if r["space"] == s]
                   for s in spaces_svc.SPACES
                   if any(r["space"] == s for r in recs)},
        "spaceSelection": space_selection,
        # excluded before ranking, with reasons — honesty over silence
        "rejected": rejected,
        # multiple futures, never one prediction (spec §9): how the ranked
        # list distributes across the five path shapes
        "futures": {p: [r["title"] for r in recs if r["path"] == p]
                    for p in ("evolution", "leverage", "adventure",
                              "entrepreneurial", "curiosity")
                    if any(r["path"] == p for r in recs)},
        "emergingClusters": emerging,
        "meta": {
            "profileHash": h,
            "candidateBasis": gen["basis"],
            "geography": geography,
            "queries": qs["queries"],
            "liveMarket": (
                {"enabled": False, "why": live_why} if not live_ok
                else {"enabled": True, "runs": live_runs} if sweep == "inline"
                else {"enabled": True, "state": "refreshing",
                      "jobId": sweep_job_id,
                      "note": "live sweep running in the background — stored "
                              "and official evidence shown meanwhile"}),
            "semanticMatching": bool(vectors),
            "weights": ranker.WEIGHTS,
            "computedAt": datetime.utcnow().isoformat() + "Z",
        },
        "cache": {"hit": False},
    }
    db.add(DiscoveryCache(session_id=session.id, kind="recommendations",
                          profile_hash=h, payload=payload))
    db.flush()
    return payload
