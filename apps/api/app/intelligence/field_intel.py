"""FIELD INTELLIGENCE — "See what's changing in my field."

Not a news reader and not an LLM trends page: a grounded engine that answers
"what is changing in the professional world I operate in, what proves it,
and why does it matter to ME" — built entirely over evidence stores the
system already has (WISource / WISourceObservation / WIMarketSignal, the
stored MarketPosting windows) and the existing Human Opportunity Profile.

The claim-evidence contract is structural (§22): `make_signal` is the ONLY
way a FieldSignal comes into existence, and it refuses to exist without a
source — no source, no claim. A direction other than "unknown" requires a
baseline (§7/§31): one observation is "observed", never "growing". Source
quality reuses the repo's own class-weight model (world/sources.py) mapped
to four tiers; corroboration across source classes raises confidence,
identical sources are never double-counted, and disagreeing source classes
surface as status="contested" with both sides preserved (§23-24).

Field derivation starts from the person's CurrentWorld — profession, domain,
organization type, geography, direction — with the ontology as reference
resolution only; the engine works for a field it has never seen because the
matching terms come from what the person said (§2). Relevance to the person
is computed, explainable and conservative: a signal from an unrelated
industry never becomes relevant because it merely contains "AI" — generic
tokens carry no match (§11-§12, test 6).

Sources are pluggable (§33): adapters normalize into the same FieldSignal
schema through `register_adapter`; the built-ins read the official signal
store and the stored job-market windows. Nothing here crawls synchronously —
staleness enqueues the existing targeted-refresh queue and the payload says
"refreshing", never pretending stale evidence is live (§35-36).

The LLM (field_brief_v1) may re-phrase a signal's card; every number in its
output must already exist in the structured input for that signal or the
line is rejected wholesale — the model makes evidence readable, it never
manufactures it (§25-26)."""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from ..llm import gateway
from ..models import (DiscoverSession, DiscoveryCache, DiscoveryFeedback,
                      WIMarketSignal, WISource)
from ..world.sources import SOURCE_CLASS_WEIGHT

FIELD_INTEL_VERSION = "field_intel_v1"

SIGNAL_TYPES = ("REGULATION", "TECHNOLOGY", "EMPLOYMENT", "SKILLS",
                "BUSINESS_MODELS", "CUSTOMER_BEHAVIOR", "PRICING",
                "INVESTMENT", "COMPETITION", "WORKFLOW", "TOOLS", "ADOPTION",
                "RESEARCH", "POLICY", "DEMAND", "SUPPLY", "ECONOMICS")

# the official signal store's constructs, mapped to field-signal types —
# a construct this map doesn't know surfaces as ADOPTION, never invented
_CONSTRUCT_TYPE = {
    "demand_direction": "DEMAND", "posting_volume": "DEMAND",
    "self_employment_prevalence": "BUSINESS_MODELS",
    "salary_level": "ECONOMICS", "tool_adoption": "TOOLS",
    "skills": "SKILLS", "regulation": "REGULATION",
}


# ---------------- source tiers: the repo's own quality model (§5) --------

def source_tier(source_type: str) -> int:
    w = SOURCE_CLASS_WEIGHT.get(source_type, SOURCE_CLASS_WEIGHT["other"])
    if w >= 0.9:
        return 1          # official / government / regulatory
    if w >= 0.7:
        return 2          # professional body / research / education
    if w >= 0.45:
        return 3          # job market / company / reputable secondary
    return 4              # weak / contextual / discovery-only


def _freshness(observed_at: datetime | None) -> str:
    if not observed_at:
        return "unknown"
    days = (datetime.utcnow() - observed_at).total_seconds() / 86400
    if days <= 7:
        return "fresh"
    if days <= 30:
        return "recent"
    if days <= 90:
        return "aging"
    return "stale"


def _confidence_label(value: float) -> str:
    """§45: no fake precision — labels outward, the number stays internal."""
    if value >= 0.7:
        return "high confidence"
    if value >= 0.45:
        return "moderate confidence"
    if value > 0.2:
        return "limited evidence"
    return "insufficient evidence"


# ---------------- the claim-evidence contract (§22) ----------------------

def make_signal(*, signal_type: str, claim: str, sources: list[dict],
                observed_at: datetime | None, direction: str = "unknown",
                magnitude: float | None = None, window: str | None = None,
                baseline: dict | None = None, geography: str = "*",
                contested: bool = False, conflicts: list | None = None,
                terms: list[str] | None = None) -> dict | None:
    """The only constructor. No source → no signal (§6, test 1). No
    baseline → no direction and no magnitude (§7/§31, test 2)."""
    sources = [s for s in (sources or []) if s.get("name")]
    if not claim or not sources:
        return None
    if baseline is None or baseline.get("previous") in (None, 0):
        direction, magnitude = "unknown", None
    # dedupe identical sources — corroboration means DIFFERENT sources (§23)
    seen, unique = set(), []
    for s in sources:
        key = (s["name"], s.get("type"))
        if key in seen:
            continue
        seen.add(key)
        unique.append({**s, "tier": source_tier(s.get("type") or "other")})
    best_tier = min(s["tier"] for s in unique)
    diversity = len({s.get("type") for s in unique})
    quality = max(SOURCE_CLASS_WEIGHT.get(s.get("type") or "other", 0.3)
                  for s in unique)
    confidence = min(0.95, quality * (0.6 + 0.12 * min(3, diversity))
                     * (0.75 if _freshness(observed_at) in ("aging", "stale",
                                                            "unknown") else 1.0))
    if contested:
        confidence = min(confidence, 0.45)
    sid = hashlib.sha256(
        f"{signal_type}:{claim}:{geography}".encode()).hexdigest()[:16]
    return {
        "id": sid,
        "type": signal_type if signal_type in SIGNAL_TYPES else "ADOPTION",
        "claim": claim.strip()[:240],
        "direction": direction,
        "magnitude": magnitude,
        "window": window,
        "baseline": baseline,
        "observedAt": observed_at.isoformat() + "Z" if observed_at else None,
        "freshness": _freshness(observed_at),
        "geography": geography,
        "sources": unique,
        "corroboration": ("multi_source" if diversity > 1
                          else "single_source"),
        "status": "contested" if contested else "supported",
        "conflicts": conflicts or [],
        "evidenceNote": "Evidence is mixed." if contested else None,
        "confidence": round(confidence, 2),
        "confidenceLabel": _confidence_label(confidence),
        "_terms": [t.lower() for t in (terms or [])],
    }


# ---------------- the field (§2) -----------------------------------------

def derive_field(db: Session, session: DiscoverSession) -> dict:
    from .. import my_unbify
    from ..world import ontology
    sig = my_unbify.signals(session)
    ident = sig["world"]["identity"]
    pc = session.practical_context or {}
    resolved = ontology.resolve_user_occupation(db, session) or {}
    occupation_id = (resolved["candidates"][0]["occupationId"]
                     if resolved.get("status") == "resolved"
                     and resolved.get("candidates") else None)
    return {
        "profession": ident.get("primaryRole"),
        "domain": ident.get("domain"),
        "organizationType": ident.get("organizationType"),
        "geography": pc.get("geography") or "*",
        "direction": sig["world"]["direction"]["direction"],
        "terms": ident.get("domainTerms") or [],
        "occupationId": occupation_id,
        "known": bool(ident.get("known")),
    }


# ---------------- pluggable adapters (§33) -------------------------------

_ADAPTERS: list = []


def register_adapter(fn) -> None:
    """An adapter: (db, field) -> list[signal dicts built via make_signal].
    Anything not built through make_signal cannot enter the brief."""
    if fn not in _ADAPTERS:
        _ADAPTERS.append(fn)


def _official_signals_adapter(db: Session, field: dict) -> list[dict]:
    """The official signal store: quality-weighted aggregates with their own
    provenance, windows and preserved conflicts."""
    if not field.get("occupationId"):
        return []
    from ..world import signals as wsignals
    rows = (db.query(WIMarketSignal)
            .filter_by(occupation_id=field["occupationId"]).all())
    names = {}
    out = []
    for row in rows:
        ev = wsignals.demand_evidence(db, row)
        srcs = []
        for name in ev.get("sources") or []:
            if name not in names:
                src_row = db.query(WISource).filter_by(name=name).first()
                names[name] = src_row.type if src_row else "other"
            srcs.append({"name": name, "type": names[name],
                         "publishedAt": None, "url": None})
        cite = next((c for c in ev.get("citations") or []
                     if c.get("growthPct") is not None), None)
        if cite:
            claim = (f"{cite['note']}: {cite['growthPct']:+g}% "
                     f"({cite.get('horizon') or 'stated horizon'})")
            baseline = {"previous": "projection baseline",
                        "current": f"{cite['growthPct']:+g}%"}
            direction = "up" if cite["growthPct"] > 0 else "down"
            s = make_signal(
                signal_type=_CONSTRUCT_TYPE.get(row.construct, "ADOPTION"),
                claim=claim, sources=srcs, observed_at=row.updated_at,
                direction=direction, magnitude=abs(float(cite["growthPct"])),
                window=cite.get("horizon"), baseline=baseline,
                geography=row.geography,
                contested=bool(row.conflicts), conflicts=row.conflicts,
                terms=field["terms"])
        else:
            note = next((c.get("note") for c in ev.get("citations") or []
                         if c.get("note")), None)
            claim = note or (f"Official reading on "
                             f"{row.construct.replace('_', ' ')} for your field")
            s = make_signal(
                signal_type=_CONSTRUCT_TYPE.get(row.construct, "ADOPTION"),
                claim=f"Observed — {claim}", sources=srcs,
                observed_at=row.updated_at, geography=row.geography,
                contested=bool(row.conflicts), conflicts=row.conflicts,
                terms=field["terms"])
        if s:
            out.append(s)
    return out


def _job_market_adapter(db: Session, field: dict) -> list[dict]:
    """Stored postings: demand windows with real baselines, skills that
    appear NEXT TO the person's work, and a single-currency salary median.
    Everything is computed from stored observations — no live call here."""
    from . import market
    terms = [t for t in ([field.get("profession")] + field["terms"]) if t]
    if not terms:
        return []
    postings = market.candidate_postings(db, terms[0], terms[:6],
                                         field.get("geography") or "*")
    if not postings:
        return []
    stats = market.postings_stats(db, postings)
    last = stats.get("lastRetrievedAt")
    observed = None
    if last:
        try:
            observed = datetime.fromisoformat(last.rstrip("Z"))
        except ValueError:
            observed = None
    src = [{"name": "Live job postings (company career sites via Apify)",
            "type": "job_board", "publishedAt": last,
            "url": (stats.get("sampleUrls") or [None])[0]}]
    out = []
    w90 = (stats.get("windows") or {}).get("90d") or {}
    cur, prev = w90.get("current") or 0, w90.get("previous")
    if cur or prev:
        if prev:
            pct = round(100 * (cur - prev) / prev)
            s = make_signal(
                signal_type="DEMAND",
                claim=(f"Postings near your field: {cur} in the last 90 days "
                       f"vs {prev} the previous 90 ({pct:+d}%)"),
                sources=src, observed_at=observed,
                direction="up" if pct > 0 else ("down" if pct < 0 else "stable"),
                magnitude=abs(pct), window="90d",
                baseline={"previous": prev, "current": cur},
                geography=field.get("geography") or "*", terms=field["terms"])
        else:
            s = make_signal(
                signal_type="DEMAND",
                claim=(f"Observed — {cur} postings near your field in the "
                       f"last 90 days (no earlier baseline yet)"),
                sources=src, observed_at=observed,
                geography=field.get("geography") or "*", terms=field["terms"])
        if s:
            out.append(s)
    top = [(k, n) for k, n in (stats.get("topSkills") or []) if n >= 3][:2]
    for skill, n in top:
        s = make_signal(
            signal_type="SKILLS",
            claim=(f"Observed — \"{skill}\" appears in {n} of "
                   f"{stats['postings']} stored postings near your field"),
            sources=src, observed_at=observed,
            geography=field.get("geography") or "*",
            terms=[*field["terms"], skill])
        if s:
            out.append(s)
    sal = stats.get("salary")
    if sal:
        s = make_signal(
            signal_type="ECONOMICS",
            claim=(f"Observed — median advertised salary near your field: "
                   f"{sal['median']:,} {sal['currency']} "
                   f"({sal['samples']} labeled postings)"),
            sources=src, observed_at=observed,
            geography=field.get("geography") or "*", terms=field["terms"])
        if s:
            out.append(s)
    return out


register_adapter(_official_signals_adapter)
register_adapter(_job_market_adapter)


# ---------------- relevance: computed and explainable (§11-12) -----------

_GENERIC = {"ai", "new", "work", "working", "tools", "data", "growth",
            "technology", "digital", "remote", "senior", "management"}


def _tokens(*texts) -> set[str]:
    out: set[str] = set()
    for t in texts:
        out |= set(re.findall(r"[a-z]{3,}", str(t or "").lower()))
    return out - _GENERIC


def relevance(signal: dict, field: dict, profile: dict,
              leverage_moves: list[dict], sig_state: dict) -> dict:
    """Why THIS person should care — reasons are computed facts the LLM may
    phrase but can never invent. Generic tokens ('AI') carry no match: an
    unrelated industry's AI headline stays irrelevant (test 6)."""
    reasons, score = [], 0.0
    field_tokens = _tokens(field.get("profession"), field.get("domain"),
                           " ".join(field.get("terms") or []))
    signal_tokens = _tokens(signal["claim"], " ".join(signal.get("_terms") or []))
    overlap = field_tokens & signal_tokens
    if overlap:
        score += 0.45
        reasons.append({"code": "field_match",
                        "fact": f"speaks to your field ({', '.join(sorted(overlap)[:3])})"})
    cap_names = {c.get("name", "") for c in profile.get("capabilities") or []}
    cap_overlap = signal_tokens & _tokens(" ".join(cap_names))
    if cap_overlap:
        score += 0.25
        reasons.append({"code": "capability_overlap",
                        "fact": f"overlaps your capability: {sorted(cap_overlap)[0]}"})
    move = next((m for m in leverage_moves
                 if _tokens(m.get("activity")) & signal_tokens), None)
    if move:
        score += 0.2
        reasons.append({"code": "leverage_link",
                        "fact": f"touches work you could already leverage: {move['activity']}",
                        "moveKey": move["key"]})
    if signal["type"] in ("DEMAND", "EMPLOYMENT", "SKILLS") and \
            sig_state.get("statedDirection") in ("job", "grow_current"):
        score += 0.1
        reasons.append({"code": "direction_match",
                        "fact": "bears on the direction you said you're taking"})
    return {"score": round(min(1.0, score), 2), "reasons": reasons,
            "leverageMove": move["key"] if move else None}


# ---------------- implication, action, routing (§13, §40, §42) -----------

_TYPE_IMPLICATION = {
    "DEMAND": "the market around the work you already do is moving",
    "SKILLS": "what employers ask for beside your work is shifting",
    "ECONOMICS": "the economics of your kind of work are on record",
    "BUSINESS_MODELS": "how people in your field structure their work is shifting",
    "TOOLS": "the tooling around your workflow is changing",
    "WORKFLOW": "the way this work is done is changing",
    "REGULATION": "the rules your field operates under are moving",
    "ADOPTION": "your field's adoption picture is on record",
}

_ROUTE_INVITES = {
    "career": ("This change bears on the capabilities your field asks for.",
               "Grow it with Career"),
    "marketplace_need": ("This change may reveal something worth building.",
                         "Find a builder on Marketplace"),
    "suite": ("This change touches how you operate.", "Build it with Suite"),
    "brain": ("This is field knowledge your organization should keep and use.",
              "Give it a memory with Brain"),
}


def _route(signal: dict, sig_state: dict) -> dict | None:
    t = signal["type"]
    if t in ("WORKFLOW", "TOOLS", "ADOPTION") and sig_state.get("operating"):
        product = "suite"
    elif t in ("REGULATION", "RESEARCH", "POLICY") \
            and sig_state.get("teamSize") in ("2_5", "6_20", "20_plus") \
            and sig_state.get("knowledgeComplexity") in ("yes", "a_little"):
        product = "brain"
    elif t in ("WORKFLOW", "REGULATION") and sig_state.get("buildNeed") == "yes":
        product = "marketplace_need"
    elif t in ("SKILLS", "EMPLOYMENT") \
            and sig_state.get("statedDirection") in ("job", "grow_current"):
        product = "career"
    else:
        return None
    need, invite = _ROUTE_INVITES[product]
    return {"product": product, "need": need, "invite": invite}


def _actions_for(signal: dict, rel: dict, leverage_moves: list[dict]) -> dict:
    out = {"watch": f"Keep an eye on this — it is {signal['freshness']} evidence "
                    f"({signal['confidenceLabel']})."}
    src = signal["sources"][0]
    out["understand"] = f"Read the primary source: {src['name']}."
    move = next((m for m in leverage_moves
                 if m["key"] == rel.get("leverageMove")), None)
    if move:
        out["act"] = move["firstExperiment"]
    elif signal["type"] == "SKILLS" and signal["direction"] != "down":
        out["act"] = ("Spend one evening testing it against a real piece of "
                      "your own work.")
    return out


# ---------------- ranking (§30) ------------------------------------------

_FRESH_W = {"fresh": 1.0, "recent": 0.85, "aging": 0.6, "stale": 0.3,
            "unknown": 0.45}


def _rank_key(signal: dict, rel: dict, fb: dict) -> float:
    novelty = 1.0
    answer = fb.get(signal["id"])
    if answer == "KNEW_IT":
        novelty = 0.4
    if answer == "NOT_RELEVANT":
        novelty = 0.15
    if answer in ("USEFUL", "TELL_ME_MORE", "CHANGES_SOMETHING"):
        novelty = 1.2
    actionability = 1.1 if signal.get("_actions", {}).get("act") else 1.0
    magnitude = min(1.0, (signal["magnitude"] or 0) / 50) if signal["magnitude"] else 0.3
    return (signal["confidence"] * 0.3
            + _FRESH_W[signal["freshness"]] * 0.2
            + magnitude * 0.1
            + rel["score"] * 0.4) * novelty * actionability


# ---------------- LLM: readable, never generative of facts (§25-26) ------

_NUM = re.compile(r"\d[\d,.]*")


def _grounded(text: str | None, allowed: str) -> str | None:
    """Every number in the model's line must already exist in the structured
    input for that signal — an invented statistic kills the whole line."""
    if not text or not isinstance(text, str):
        return None
    text = text.strip()[:240]
    allowed_nums = set(_NUM.findall(allowed))
    for num in _NUM.findall(text):
        if num not in allowed_nums:
            return None
    return text or None


def _narrate(db: Session, signals: list[dict], field: dict) -> dict:
    out = gateway.generate(db, "field_brief_v1", {
        "field": {k: field.get(k) for k in ("profession", "domain")},
        "signals": [{"id": s["id"], "claim": s["claim"],
                     "type": s["type"], "direction": s["direction"],
                     "window": s["window"],
                     "relevanceFacts": [r["fact"] for r in
                                        s["_relevance"]["reasons"]]}
                    for s in signals],
    })
    if not out or not isinstance(out, dict):
        return {}
    lines = {}
    for item in out.get("signals") or []:
        if not isinstance(item, dict):
            continue
        target = next((s for s in signals if s["id"] == item.get("id")), None)
        if not target:
            continue                     # invented signals die here (§25)
        basis = target["claim"] + " " + " ".join(
            r["fact"] for r in target["_relevance"]["reasons"])
        what = _grounded(item.get("whatChanged"), basis)
        why = _grounded(item.get("whyYou"), basis)
        if what or why:
            lines[target["id"]] = {"whatChanged": what, "whyYou": why}
    return lines


# ---------------- the brief (§29) ----------------------------------------

_CACHE_TTL_HOURS = 6


def _feedback_state(db: Session, session: DiscoverSession) -> dict[str, str]:
    rows = (db.query(DiscoveryFeedback)
            .filter_by(session_id=session.id, subject_kind="field_signal")
            .order_by(DiscoveryFeedback.created_at.asc()).all())
    return {r.subject_key: r.answer for r in rows}


def _fingerprint(field: dict, profile_hash: str, fb: dict) -> str:
    basis = {"version": FIELD_INTEL_VERSION, "profile": profile_hash,
             "field": {k: field.get(k) for k in
                       ("profession", "domain", "occupationId", "geography")},
             "terms": sorted(field.get("terms") or []),
             "feedback": sorted(fb.items())}
    return hashlib.sha256(
        json.dumps(basis, sort_keys=True, default=str).encode()).hexdigest()[:32]


def brief(db: Session, session: DiscoverSession, force: bool = False) -> dict:
    from .. import my_unbify
    from . import ai_leverage, profile as profile_svc

    extracted = profile_svc.extract(db, session)
    profile = extracted["profile"]
    field = derive_field(db, session)
    sig_state = my_unbify.signals(session)
    fb = _feedback_state(db, session)
    h = _fingerprint(field, extracted["profileHash"], fb)

    cached_row = (db.query(DiscoveryCache)
                  .filter_by(session_id=session.id, kind="field_intel",
                             profile_hash=h)
                  .order_by(DiscoveryCache.created_at.desc()).first())
    if cached_row and not force:
        age_h = (datetime.utcnow() - cached_row.created_at).total_seconds() / 3600
        if age_h <= _CACHE_TTL_HOURS:
            return {**cached_row.payload,
                    "lastCheckedAt": cached_row.created_at.isoformat() + "Z",
                    "cache": {"hit": True}}

    lev = ai_leverage.field(db, session)
    leverage_moves = [m for tier in ("now", "next", "beyond")
                      for m in lev.get(tier, [])]

    raw: list[dict] = []
    for adapter in list(_ADAPTERS):
        try:
            raw.extend(s for s in (adapter(db, field) or []) if s)
        except Exception:
            continue                       # one broken adapter never blanks the brief
    for s in raw:
        s["_relevance"] = relevance(s, field, profile, leverage_moves, sig_state)
        s["_actions"] = _actions_for(s, s["_relevance"], leverage_moves)
    relevant = [s for s in raw if s["_relevance"]["score"] > 0]
    relevant.sort(key=lambda s: -_rank_key(s, s["_relevance"], fb))
    top = relevant[:3]

    narrated = _narrate(db, top, field) if top else {}

    def _card(s: dict) -> dict:
        line = narrated.get(s["id"]) or {}
        return {
            "id": s["id"], "type": s["type"],
            "whatChanged": line.get("whatChanged") or s["claim"],
            "whyYou": line.get("whyYou") or "; ".join(
                r["fact"] for r in s["_relevance"]["reasons"][:2]),
            "relevanceReasons": [r["fact"] for r in s["_relevance"]["reasons"]],
            "implication": _TYPE_IMPLICATION.get(s["type"],
                                                 "something in your field is on record"),
            "direction": s["direction"], "magnitude": s["magnitude"],
            "window": s["window"], "baseline": s["baseline"],
            "freshness": s["freshness"], "observedAt": s["observedAt"],
            "status": s["status"], "evidenceNote": s["evidenceNote"],
            "conflicts": s["conflicts"],
            "confidenceLabel": s["confidenceLabel"],
            "corroboration": s["corroboration"],
            "sources": [{k: v for k, v in src.items()} for src in s["sources"]],
            "actions": s["_actions"],
            "route": _route(s, sig_state),
            "leverageMove": s["_relevance"]["leverageMove"],
        }

    # staleness never masquerades as live: old or missing evidence enqueues
    # the existing targeted-refresh queue and says so (§36)
    refreshing = False
    if field.get("known") and (not top or all(
            s["freshness"] in ("aging", "stale", "unknown") for s in top)):
        from ..world import signals as wsignals
        terms = [t for t in ([field.get("profession")] + (field.get("terms") or []))
                 if t][:6]
        if terms:
            wsignals.request_targeted_refresh(
                db, field.get("occupationId"), terms,
                field.get("geography") or "*", reason="stale")
            refreshing = True

    payload = {
        "version": FIELD_INTEL_VERSION,
        "field": {k: field.get(k) for k in
                  ("profession", "domain", "organizationType", "geography")},
        "signals": [_card(s) for s in top],
        "signalCount": len(relevant),
        "status": "refreshing" if refreshing else "complete",
        "insufficient": not top,
        "insufficientNote": (
            None if top else
            "Evidence is insufficient for your field right now — nothing here "
            "will be invented to fill the space. "
            + ("Fresh evidence has been requested." if refreshing else
               "Tell us more about your work to sharpen the field.")),
        "provenance": {
            "profileHash": extracted["profileHash"],
            "adapters": len(_ADAPTERS),
            "fieldTerms": sorted(field.get("terms") or [])[:8],
            "computedAt": datetime.utcnow().isoformat() + "Z",
        },
    }
    db.add(DiscoveryCache(session_id=session.id, kind="field_intel",
                          profile_hash=h, payload=payload))
    db.flush()
    return {**payload,
            "lastCheckedAt": payload["provenance"]["computedAt"],
            "cache": {"hit": False}}
