"""MY AI TRAJECTORY — "if I use that leverage, where could it take me?"

A thin experience layer over intelligence that already exists — never a new
recommendation engine. The AI Leverage Field says where AI helps NOW; the
trajectory projects the consequence of actually using that leverage through
four horizons:

  NOW       — the leverage itself (straight from the field's moves)
  NEXT      — what becomes possible once that leverage is real: capacity,
              quality, scale, stronger decision workflows (deterministic
              consequences of the shapes in play, never market hype)
  EMERGING  — adjacent possibilities as those capabilities develop — fed by
              the field's larger moves and, when present, the CACHED
              opportunity-radar recommendations and profile-growth reads
              (opportunistic reuse; nothing here triggers a market sweep)
  BEYOND    — the larger path if the person chooses to pursue it — phrased
              by trajectory type, always marked uncertain unless evidence
              is unusually strong

The trajectory TYPE comes from continuity and intent, never from traits or
profession: AMPLIFY (stay and become more effective), EXTEND (keep the
identity, add capabilities and roles around it), TRANSFORM (a substantially
different path — only when stated). An explicit wish to preserve the
profession keeps every horizon anchored in it; transformation is never
assumed to be better than amplification.

Certainty decreases with horizon distance and is stated, not decorated:
"possible, but still uncertain" is a first-class answer. The LLM may re-line
the stages and write one grounded realization; it cannot invent a stage, a
capability, a certainty level, or a product route — unknown keys are dropped
and replacement claims are rejected at the same boundary the leverage field
uses. Cached in DiscoveryCache kind="trajectory"; the key covers the profile,
the leverage-field inputs and the person's trajectory feedback, so new
evidence recomputes the path (§15)."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime

from sqlalchemy.orm import Session

from ..llm import gateway
from ..models import DiscoverSession, DiscoveryCache, DiscoveryFeedback
from .ai_leverage import _sanitize

TRAJECTORY_VERSION = "trajectory_v1"

TYPES = ("AMPLIFY", "EXTEND", "TRANSFORM")

_TYPE_LABEL = {
    "AMPLIFY": "Amplify — become more effective at what you already do",
    "EXTEND": "Extend — keep your identity, grow what surrounds it",
    "TRANSFORM": "Transform — move toward a substantially different path",
}

# the §18 realization — deterministic, grounded in the type; the LLM may
# rephrase but never re-aim it
_TYPE_REALIZATION = {
    "AMPLIFY": ("You don't need to become an AI professional. Your advantage "
                "may come from becoming exceptionally good at using AI inside "
                "the profession you already understand."),
    "EXTEND": ("The interesting shift isn't what your job becomes — it's how "
               "much more of the work you can own once AI removes the parts "
               "that consume your time."),
    "TRANSFORM": ("Your capabilities travel. The same evidence that makes you "
                  "good at what you do today is what funds the move you "
                  "actually want to make."),
}

_PRESERVING = ("preserve_current_profession", "mostly_preserve")


# ---------------- trajectory type: continuity and intent decide ----------

def _trajectory_type(sig: dict, intent: dict) -> dict:
    world = sig["world"]
    continuity = world["continuity"]
    primary = (intent.get("primary") or {}).get("intent")
    if continuity["preference"] == "actively_wants_switch" or primary == "career_switch":
        kind, basis, conf = "TRANSFORM", "you said you want to move beyond your current profession", 0.85
    elif continuity["explicit"] and continuity["preference"] in _PRESERVING \
            or primary == "grow_current":
        kind, basis, conf = "AMPLIFY", "you said you want to grow what you already have", 0.85
    elif sig["operating"] or primary == "independence" \
            or (sig["builderCapability"] and sig["builderIntent"] in ("yes", "maybe")):
        kind = "EXTEND"
        basis = ("you're running something of your own" if sig["operating"]
                 else "your evidence points at building around what you know")
        conf = 0.6
    else:
        kind, basis, conf = "AMPLIFY", ("nothing in your evidence asks for a "
                                        "change, so the path starts where you are"), 0.4
    return {"kind": kind, "label": _TYPE_LABEL[kind], "basis": basis,
            "confidence": conf}


_EMPHASIS = {"AMPLIFY": ["now", "next"], "EXTEND": ["next", "emerging"],
             "TRANSFORM": ["emerging", "beyond"]}


# ---------------- deterministic consequences of leverage shapes ----------

_SHAPE_CONSEQUENCE = {
    "AUTOMATE": "more of the core work fits in the same hours",
    "ACCELERATE": "more of the core work fits in the same hours",
    "AUGMENT": "stronger workflows form around your judgment",
    "IMPROVE": "your output becomes more consistent without more effort",
    "SCALE": "you handle more volume without proportionally more effort",
    "PERSONALIZE": "you serve each person more individually than before",
    "DISCOVER": "your own accumulated work starts answering questions",
    "CREATE": "output that wasn't practical before becomes routine",
    "OPERATE": "the recurring work starts running on a system",
    "MONETIZE": "your expertise becomes something people can buy directly",
    "BUILD": "a product of your own becomes economically possible",
    "LEARN": "the next capability arrives in a fraction of the usual time",
}


def _dominant_mode(moves: list[dict]) -> tuple[str, str]:
    counts: dict[str, int] = {}
    for m in moves:
        counts[m["mode"]] = counts.get(m["mode"], 0) + 1
    if not counts:
        return "SOLO", "You could start this yourself."
    mode = max(counts, key=counts.get)
    label = next((m["modeLabel"] for m in moves if m["mode"] == mode), "")
    return mode, label


def _first_route(moves: list[dict]) -> dict | None:
    for m in moves:
        if m.get("route"):
            return m["route"]
    return None


def _certainty(level: str, basis: str) -> dict:
    return {"level": level, "basis": basis}


# ---------------- cached intelligence, reused opportunistically ----------

def _cached(db: Session, session: DiscoverSession, kind: str) -> dict | None:
    row = (db.query(DiscoveryCache)
           .filter_by(session_id=session.id, kind=kind)
           .order_by(DiscoveryCache.created_at.desc()).first())
    return (row.payload, row.id) if row else None


def _emerging_from_recs(recs_payload: dict | None, preserving: bool) -> list[dict]:
    """Titles the radar already ranked for THIS person — filtered by
    continuity: an explicit preserve never surfaces new-domain futures."""
    if not recs_payload:
        return []
    out = []
    for rec in (recs_payload.get("recommendations") or []):
        rel = rec.get("domainRelationship")
        if preserving and rel == "new_domain":
            continue
        if rec.get("continuityConflict"):
            continue
        missing = ((rec.get("skillOverlap") or {}).get("missing")
                   or (rec.get("skillOverlap") or {}).get("largestGap") or [])
        out.append({"title": rec.get("title"),
                    "relationship": rel,
                    "missing": missing if isinstance(missing, list) else [missing],
                    "evidence": "ranked for you by the opportunity radar"})
        if len(out) >= 2:
            break
    return out


# ---------------- capability evolution (§10) -----------------------------

def _already_have(profile: dict) -> list[str]:
    stated = [c["name"] for c in (profile.get("capabilities") or [])
              if c.get("provenance") == "stated"]
    return (stated or [c["name"] for c in (profile.get("capabilities") or [])])[:3]


# ---------------- the horizons -------------------------------------------

def _stage_now(field: dict, profile: dict) -> dict:
    moves = field.get("now") or []
    grounded = "stated_activity" in (field.get("provenance") or {}).get("tasksFrom", [])
    top = moves[0] if moves else None
    mode, mode_label = _dominant_mode(moves)
    return {
        "key": "now", "title": "Your AI leverage",
        "whatChanges": [m["expectedChange"] for m in moves[:3]],
        "whatBecomesPossible": [],
        "capabilities": {
            "alreadyHave": _already_have(profile),
            "developing": sorted({f"working with AI on {m['activity']}"
                                  for m in moves[:2]}),
            "missing": [], "newCapability": None},
        "certainty": _certainty("grounded" if grounded and moves else "likely",
                                "built from the activities you told us about"
                                if grounded else "built from your extracted profile"),
        "evidence": sorted({e for m in moves for e in m.get("evidence", [])})[:4],
        "nextStep": top["firstExperiment"] if top else None,
        "mode": mode, "modeLabel": mode_label,
        "route": _first_route(moves),
        "fromLeverage": [m["key"] for m in moves],
    }


def _stage_next(field: dict, readiness: dict) -> dict:
    now_shapes = {m["shape"] for m in (field.get("now") or [])}
    next_moves = field.get("next") or []
    consequences = sorted({_SHAPE_CONSEQUENCE[s] for s in now_shapes
                           if s in _SHAPE_CONSEQUENCE})[:3]
    mode, mode_label = _dominant_mode(next_moves)
    ready_note = ""
    if readiness.get("known") and readiness["time"]["confidence"] >= 0.4 \
            and readiness["time"]["estimate"] < -0.3:
        ready_note = " — paced to the limited time you actually have"
    top = next_moves[0] if next_moves else None
    return {
        "key": "next", "title": "What that leverage makes possible",
        "whatChanges": [m["expectedChange"] for m in next_moves[:2]],
        "whatBecomesPossible": consequences,
        "capabilities": {
            "alreadyHave": [],
            "developing": ["designing AI-assisted workflows for your own work"],
            "missing": ["judging where AI output is reliable in your field"],
            "newCapability": "running work that is partly carried by AI"},
        "certainty": _certainty("likely",
                                "follows directly from the leverage you can "
                                "apply now" + ready_note),
        "evidence": [f"consequence of your {s.lower()} leverage"
                     for s in sorted(now_shapes)][:3],
        "nextStep": top["firstExperiment"] if top else None,
        "mode": mode, "modeLabel": mode_label,
        "route": _first_route(next_moves),
        "fromLeverage": [m["key"] for m in next_moves],
    }


def _stage_emerging(field: dict, emerging_recs: list[dict], growth: dict | None,
                    identity: dict) -> dict:
    beyond_moves = field.get("beyond") or []
    possible = [r["title"] for r in emerging_recs if r.get("title")]
    missing = sorted({str(g) for r in emerging_recs for g in r.get("missing", []) if g})[:3]
    combos = []
    if growth:
        combos = [c.get("label") for c in (growth.get("emergingCombinations") or [])
                  if c.get("label")][:2]
    anchor = identity.get("primaryRole") or identity.get("domain") or "your field"
    if not possible and not combos:
        possible = [f"helping {anchor} adopt what you've made work",
                    "advisory built on your own working practice"]
        basis = ("possible, but still uncertain — we haven't checked the "
                 "market for this yet; the opportunity radar sharpens it")
        level = "uncertain"
    else:
        basis = "supported by ranked opportunities and measured capability trends"
        level = "possible"
    return {
        "key": "emerging", "title": "What could open up around it",
        "whatChanges": [m["expectedChange"] for m in beyond_moves[:2]],
        "whatBecomesPossible": (possible + combos)[:3],
        "capabilities": {
            "alreadyHave": [], "developing": [],
            "missing": missing or ["evaluating and implementing AI systems "
                                   "in your own field"],
            "newCapability": "carrying others through a change you have "
                             "already made yourself"},
        "certainty": _certainty(level, basis),
        "evidence": [r["evidence"] for r in emerging_recs][:2] or
                    (["measured capability trends (profile growth)"] if combos else []),
        "nextStep": (beyond_moves[0]["firstExperiment"] if beyond_moves else None),
        "mode": beyond_moves[0]["mode"] if beyond_moves else "UNKNOWN",
        "modeLabel": beyond_moves[0]["modeLabel"] if beyond_moves else
                     "How you'd implement this is still open.",
        "route": _first_route(beyond_moves) or
                 {"product": "career",
                  "need": "This horizon is mostly capability growth.",
                  "invite": "Grow it with Career"},
        "fromLeverage": [m["key"] for m in beyond_moves],
    }


def _stage_beyond(ttype: str, identity: dict, emerging_recs: list[dict]) -> dict:
    anchor = identity.get("primaryRole") or identity.get("domain") or "your field"
    if ttype == "AMPLIFY":
        possible = [f"shaping how {anchor} works with these tools",
                    "ownership of a larger share of the work you already do best"]
    elif ttype == "EXTEND":
        possible = ["a service or product of your own, grown around your expertise",
                    f"a practice that runs beyond your personal hours"]
    else:
        new_domain = [r["title"] for r in emerging_recs
                      if r.get("relationship") == "new_domain" and r.get("title")]
        possible = new_domain[:1] or ["a substantially different path — shaped "
                                      "by the capabilities you build next"]
    strong = ttype == "TRANSFORM" and bool(emerging_recs)
    return {
        "key": "beyond", "title": "Where this could eventually lead",
        "whatChanges": [],
        "whatBecomesPossible": possible,
        "capabilities": {"alreadyHave": [], "developing": [], "missing": [],
                         "newCapability": None},
        "certainty": _certainty("possible" if strong else "uncertain",
                                "grounded in your stated direction" if strong else
                                "possible, but still uncertain — this far out, "
                                "the path depends on choices you haven't made yet"),
        "evidence": [],
        "nextStep": None,
        "mode": "UNKNOWN", "modeLabel": "Far enough out that how is still open.",
        "route": None,
        "fromLeverage": [],
    }


# ---------------- LLM: the story, never the trajectory (§17) -------------

def _narrate(db: Session, ttype: dict, stages: list[dict], identity: dict) -> dict:
    out = gateway.generate(db, "trajectory_naming_v1", {
        "identity": {k: identity.get(k) for k in
                     ("primaryRole", "domain", "organizationType")},
        "type": ttype["kind"],
        "stages": [{"key": s["key"], "title": s["title"],
                    "whatChanges": s["whatChanges"],
                    "whatBecomesPossible": s["whatBecomesPossible"],
                    "certainty": s["certainty"]["level"]} for s in stages],
    })
    if not out or not isinstance(out, dict):
        return {}
    lines = {}
    valid = {s["key"] for s in stages}
    for item in out.get("stageLines") or []:
        if not isinstance(item, dict) or item.get("key") not in valid:
            continue                       # invented stages are dropped (§17)
        text = _sanitize(item.get("line"), True)
        if text:
            lines[item["key"]] = text
    return {"realization": _sanitize(out.get("realization"), True),
            "stageLines": lines}


# ---------------- the trajectory -----------------------------------------

def _fingerprint(field: dict, sig: dict, fb_count: int,
                 recs_id: str | None, growth_id: str | None) -> str:
    basis = {"version": TRAJECTORY_VERSION,
             "field": (field.get("provenance") or {}).get("computedAt"),
             "continuity": sig["world"]["continuity"]["preference"],
             "direction": sig["world"]["direction"]["direction"],
             "status": sig["status"], "feedback": fb_count,
             "recs": recs_id, "growth": growth_id}
    return hashlib.sha256(
        json.dumps(basis, sort_keys=True, default=str).encode()).hexdigest()[:32]


def horizons(db: Session, session: DiscoverSession, force: bool = False) -> dict:
    from .. import my_unbify
    from . import opportunity_profile, profile as profile_svc
    from .ai_leverage import field as leverage_field

    extracted = profile_svc.extract(db, session)
    profile = extracted["profile"]
    field = leverage_field(db, session)
    sig = my_unbify.signals(session)
    world = sig["world"]
    identity = world["identity"]
    intent = opportunity_profile.intent_read(db, session, profile)
    readiness = opportunity_profile.readiness_read(session)

    fb_count = (db.query(DiscoveryFeedback)
                .filter_by(session_id=session.id, subject_kind="trajectory")
                .count())
    recs = _cached(db, session, "recommendations")
    growth = _cached(db, session, "profile_growth")
    h = _fingerprint(field, sig, fb_count,
                     recs[1] if recs else None, growth[1] if growth else None)
    if not force:
        cached = (db.query(DiscoveryCache)
                  .filter_by(session_id=session.id, kind="trajectory",
                             profile_hash=h)
                  .order_by(DiscoveryCache.created_at.desc()).first())
        if cached:
            return cached.payload

    ttype = _trajectory_type(sig, intent)
    preserving = (world["continuity"]["explicit"]
                  and world["continuity"]["preference"] in _PRESERVING)
    emerging_recs = _emerging_from_recs(recs[0] if recs else None, preserving)

    stages = [
        _stage_now(field, profile),
        _stage_next(field, readiness),
        _stage_emerging(field, emerging_recs, growth[0] if growth else None,
                        identity),
        _stage_beyond(ttype["kind"], identity, emerging_recs),
    ]

    narrated = _narrate(db, ttype, stages, identity)
    for s in stages:
        line = (narrated.get("stageLines") or {}).get(s["key"])
        s["line"] = line or (s["whatChanges"][0] if s["whatChanges"]
                             else (s["whatBecomesPossible"][0]
                                   if s["whatBecomesPossible"] else ""))

    who = identity.get("primaryRole") or identity.get("domain")
    evidence_thin = (field.get("provenance") or {}).get("taskCount", 0) == 0
    now_step = stages[0]["nextStep"] or stages[1]["nextStep"]
    payload = {
        "version": TRAJECTORY_VERSION,
        "type": ttype,
        "today": {
            "line": (f"Today — {who}" if who else
                     "Today — your current world, as far as we can see it"),
            "identity": {k: identity.get(k) for k in
                         ("primaryRole", "domain", "organizationType")},
            "known": identity.get("known", False),
        },
        "stages": stages,
        "emphasis": _EMPHASIS[ttype["kind"]],
        "realization": narrated.get("realization") or _TYPE_REALIZATION[ttype["kind"]],
        # the loop's next link (final principle): the trajectory always ends
        # in one concrete, small step — the field's own top experiment
        "nextMove": ({"step": now_step,
                      "why": "small, reversible, and it produces the evidence "
                             "the next horizon needs"} if now_step else None),
        "evidenceThin": evidence_thin,
        "provenance": {
            "trajectoryVersion": TRAJECTORY_VERSION,
            "profileHash": extracted["profileHash"],
            "fieldComputedAt": (field.get("provenance") or {}).get("computedAt"),
            "usedRecommendations": bool(emerging_recs),
            "usedGrowth": bool(growth),
            "computedAt": datetime.utcnow().isoformat() + "Z",
        },
    }
    db.add(DiscoveryCache(session_id=session.id, kind="trajectory",
                          profile_hash=h, payload=payload))
    db.flush()
    return payload
