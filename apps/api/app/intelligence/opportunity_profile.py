"""OPPORTUNITY PROFILE V3 — the three decision dimensions the trait profile
is not: INTENT (what this person is actually trying to do, with a horizon),
READINESS (whether they can act now), and LEVERAGE (what they already hold
that compounds). Each is a deterministic read over MEASURED state — stated
directions, extracted facts, journey dimensions with confidence — never a
leap from trait to intention: high autonomy is not entrepreneurial intent,
and wanting something is not being ready for it.

Every read carries confidence, provenance and a known flag; the ranking
components built from them are coverage-flagged, so an unmeasured dimension
is honestly unscored — unknown never becomes low. Versions: intent_v1,
readiness_v1, leverage_v1."""
from __future__ import annotations

from sqlalchemy.orm import Session

from ..models import DiscoverSession, DiscoveryFeedback, ProfileVersion

INTENT_VERSION = "intent_v1"
READINESS_VERSION = "readiness_v1"
LEVERAGE_VERSION = "leverage_v1"

MIN_DIM_CONFIDENCE = 0.4


def _dim(session: DiscoverSession, name: str) -> tuple[float, float]:
    d = (session.dimensions or {}).get(name, {})
    return float(d.get("estimate", 0.0)), float(d.get("confidence", 0.0))


# ---------------- INTENT ----------------

def intent_read(db: Session, session: DiscoverSession, profile: dict) -> dict:
    """What is this person actually trying to do? Built from EXPLICIT
    statements first (the workspace direction question), extracted facts
    second (founder status, commercial evidence), measured pressure third.
    A stated direction outranks everything a trait profile implies."""
    pc = session.practical_context or {}
    intents: dict[str, dict] = {}

    def add(intent, strength, confidence, horizon, source):
        cur = intents.get(intent)
        if cur and cur["confidence"] >= confidence:
            cur["sources"].append(source)
            return
        intents[intent] = {"intent": intent, "strength": round(strength, 2),
                           "confidence": round(confidence, 2), "horizon": horizon,
                           "sources": ([*cur["sources"], source] if cur else [source])}

    stated = pc.get("_direction_intent")          # grow_current | job | business | unsure
    if stated == "business":
        add("independence", 0.9, 0.85, "next_3_months", "stated_direction")
    elif stated == "job":
        add("stable_employment", 0.9, 0.85, "now", "stated_direction")
    elif stated == "grow_current":
        add("grow_current", 0.9, 0.85, "now", "stated_direction")

    # V4: explicit career continuity is the strongest intent evidence there is.
    # "I don't want to leave medicine" is a direction, stated — it outranks
    # everything a status or trait implies.
    continuity = pc.get("career_continuity")
    if continuity == "preserve":
        add("grow_current", 0.9, 0.9, "now", "explicit_statement")
    elif continuity == "switch":
        add("career_switch", 0.9, 0.9, "now", "explicit_statement")

    ei = profile.get("entrepreneurial_intent", "none")
    if ei == "operating":
        add("independence", 0.9, 0.8, "now", "operating_business")
    elif ei == "active":
        add("independence", 0.7, 0.6, "next_3_months", "commercial_evidence")
    elif ei == "curious":
        add("independence", 0.4, 0.45, "future", "expressed_curiosity")

    urgency, u_conf = _dim(session, "income_urgency")
    if u_conf >= MIN_DIM_CONFIDENCE and urgency >= 0.3:
        add("increase_income", min(0.9, 0.5 + urgency / 2), u_conf, "now",
            "measured_income_urgency")

    # behavior: explicit "I would definitely explore this" answers are intent
    # evidence — weak individually, calibrated by count
    definite = (db.query(DiscoveryFeedback)
                .filter_by(session_id=session.id, subject_kind="recommendation",
                           answer="DEFINITELY").count())
    if definite >= 2:
        add("actively_exploring", min(0.8, 0.4 + 0.1 * definite),
            min(0.7, 0.3 + 0.1 * definite), "now", "opportunity_exploration")

    ordered = sorted(intents.values(),
                     key=lambda i: -(i["strength"] * i["confidence"]))
    return {"version": INTENT_VERSION, "known": bool(ordered),
            "primary": ordered[0] if ordered else None, "intents": ordered,
            "statedDirection": (stated if stated in
                                ("grow_current", "job", "business", "unsure") else None)}


def intent_fit(candidate: dict, read: dict) -> dict:
    """How this candidate's SHAPE matches what the person is trying to do.
    A stated direction overrides trait-implied fit in both directions
    (spec §18): 'stable employment' caps business shapes low; stated
    'business' lifts them regardless of a moderate disposition. V4: growth
    and switch intents read the candidate's relationship to the person's
    CURRENT WORLD — "grow what I already do" is about the domain, not about
    the employment/business shape of the opportunity."""
    if not read["known"]:
        return {"value": 0.0, "known": False}
    s = {i["intent"]: i for i in read["intents"]}
    ind = s.get("independence")
    job = s.get("stable_employment")
    t = candidate.get("type")
    rel = candidate.get("domainRelationship")
    grow = s.get("grow_current")
    switch = s.get("career_switch")
    if grow and rel:
        v = {"within_current_domain": 0.95, "adjacent_to_current_domain": 0.6,
             "new_domain": 0.15}.get(rel, 0.55)
        return {"value": v, "known": True, "primary": (read["primary"] or {}).get("intent")}
    if switch and rel:
        v = {"within_current_domain": 0.3, "adjacent_to_current_domain": 0.65,
             "new_domain": 0.9}.get(rel, 0.6)
        return {"value": v, "known": True, "primary": (read["primary"] or {}).get("intent")}
    if t == "business":
        if job and not ind:
            v = 0.15                       # stated employment intent — respected
        elif ind:
            v = ind["strength"] * (0.6 if ind["horizon"] == "future" else 1.0)
        else:
            v = 0.4
    elif t == "career":
        if job:
            v = job["strength"]
        elif ind and ind["strength"] >= 0.7 and ind["horizon"] != "future" and not grow:
            # actively leaving employment — but never inferred for someone
            # whose stated direction is growing what they already run
            v = 0.35
        else:
            v = 0.55
    else:                                   # skill / transition: preparation
        v = 0.6 if (ind and ind["horizon"] in ("next_3_months", "future")) else 0.5
        if s.get("increase_income") and t == "transition":
            v = max(v, 0.6)
    return {"value": round(max(0.0, min(1.0, v)), 3), "known": True,
            "primary": (read["primary"] or {}).get("intent")}


# ---------------- READINESS ----------------

def readiness_read(session: DiscoverSession) -> dict:
    """Can this person act NOW? Time, capital, and financial pressure — the
    journey's measured economics, not desire. Unknown stays unknown."""
    time_est, time_conf = _dim(session, "time_availability")
    cap_est, cap_conf = _dim(session, "capital_availability")
    urg_est, urg_conf = _dim(session, "income_urgency")
    known = any(c >= MIN_DIM_CONFIDENCE for c in (time_conf, cap_conf, urg_conf))
    return {"version": READINESS_VERSION, "known": known,
            "time": {"estimate": round(time_est, 2), "confidence": round(time_conf, 2)},
            "capital": {"estimate": round(cap_est, 2), "confidence": round(cap_conf, 2)},
            "pressure": {"estimate": round(urg_est, 2), "confidence": round(urg_conf, 2)}}


def readiness_fit(candidate: dict, read: dict) -> dict:
    """What this candidate's shape DEMANDS against what the person has.
    High intent with low capital/time yields a low readiness fit for a
    business shape — the path to it goes through preparation, not denial."""
    if not read["known"]:
        return {"value": 0.0, "known": False}

    def val(part, weight_if_known):
        p = read[part]
        return (p["estimate"] * weight_if_known
                if p["confidence"] >= MIN_DIM_CONFIDENCE else 0.0)

    t = candidate.get("type")
    if t == "business":
        v = 0.5 + val("time", 0.25) + val("capital", 0.25) - val("pressure", 0.20)
    elif t == "transition":
        v = 0.55 + val("time", 0.30) - val("pressure", 0.10)
    elif t == "skill":
        v = 0.6 + val("time", 0.30)
    else:                                   # career: a job ANSWERS pressure
        v = 0.6 + val("pressure", 0.15)
    return {"value": round(max(0.0, min(1.0, v)), 3), "known": True}


# ---------------- LEVERAGE ----------------

_LEVERAGE_DIMS = ("domain_expertise", "network", "credentials", "audience",
                  "reputation", "geographic_access")

# which assets compound for which candidate shape — structural, versioned
_ASSET_RELEVANCE = {
    "business": {"network": 0.30, "audience": 0.25, "reputation": 0.20,
                 "domain_expertise": 0.25},
    "career": {"credentials": 0.35, "domain_expertise": 0.40, "reputation": 0.25},
    "transition": {"domain_expertise": 0.50, "network": 0.30, "credentials": 0.20},
    "skill": {"domain_expertise": 0.60, "credentials": 0.40},
}


def leverage_read(session: DiscoverSession) -> dict:
    """What this person already holds that compounds — the measured leverage
    dims, assets only when the journey established them."""
    assets = []
    for dim in _LEVERAGE_DIMS:
        est, conf = _dim(session, dim)
        if conf >= MIN_DIM_CONFIDENCE and est > 0.15:
            assets.append({"asset": dim, "strength": round(est, 2),
                           "confidence": round(conf, 2)})
    return {"version": LEVERAGE_VERSION, "known": bool(assets),
            "assets": sorted(assets, key=lambda a: -(a["strength"] * a["confidence"]))}


def leverage_fit(candidate: dict, read: dict) -> dict:
    """Asset strength × opportunity relevance × confidence — 'why THIS
    person', computed, never narrated into existence."""
    if not read["known"]:
        return {"value": 0.0, "known": False, "drivers": []}
    rel = _ASSET_RELEVANCE.get(candidate.get("type") or "career",
                               _ASSET_RELEVANCE["career"])
    by_name = {a["asset"]: a for a in read["assets"]}
    total = used = 0.0
    drivers = []
    for asset, weight in rel.items():
        a = by_name.get(asset)
        if not a:
            continue
        contribution = a["strength"] * a["confidence"] * weight
        total += contribution
        used += weight
        drivers.append({"asset": asset, "contribution": round(contribution, 3)})
    value = total / used if used else 0.0
    return {"value": round(max(0.0, min(1.0, value)), 3), "known": True,
            "drivers": sorted(drivers, key=lambda d: -d["contribution"])[:3]}


# ---------------- LONGITUDINAL DELTA ----------------

def profile_delta(db: Session, session: DiscoverSession) -> dict:
    """What changed since the previous checkpoint — dims that moved, new
    contradictions, corrections, intent changes — each with the evidence
    that moved it (provenance lives on the construct states themselves)."""
    versions = (db.query(ProfileVersion).filter_by(session_id=session.id)
                .order_by(ProfileVersion.created_at.desc()).limit(1).all())
    prev = versions[0] if versions else None
    prev_dims = (prev.dimensions if prev else {}) or {}
    cur_dims = session.dimensions or {}
    changes = []
    for dim, d in cur_dims.items():
        p = prev_dims.get(dim, {})
        de = round(d.get("estimate", 0) - p.get("estimate", 0), 2)
        dc = round(d.get("confidence", 0) - p.get("confidence", 0), 2)
        if abs(de) >= 0.1 or abs(dc) >= 0.1:
            changes.append({"dim": dim, "estimateDelta": de, "confidenceDelta": dc,
                            "evidenceCount": d.get("evidence_count", 0),
                            "sources": d.get("sources", {})})
    prev_contra = {c["dim"] for c in (prev.contradictions if prev else [])}
    new_contra = [c for c in (session.contradictions or [])
                  if c["dim"] not in prev_contra]
    prev_intent = ((prev.practical_context or {}).get("_direction_intent")
                   if prev else None)
    cur_intent = (session.practical_context or {}).get("_direction_intent")
    return {"since": prev.checkpoint if prev else None,
            "sinceAt": prev.created_at.isoformat() + "Z" if prev else None,
            "dimensionChanges": sorted(changes,
                                       key=lambda c: -abs(c["estimateDelta"]))[:12],
            "newContradictions": new_contra,
            "intentChange": ({"from": prev_intent, "to": cur_intent}
                             if cur_intent != prev_intent else None),
            "evidenceAdded": (sum(d.get("evidence_count", 0) for d in cur_dims.values())
                              - (prev.evidence_count if prev else 0))}
