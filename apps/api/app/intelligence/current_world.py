"""CURRENT WORLD (V4) — the world the person already operates in, held apart
from who they are. Profession is context, never personality: a doctor is not
"low risk tolerance", a founder status is not a wish to leave anything.

Three structured reads, all deterministic over stored facts, all versioned:

  identity   — ProfessionalIdentity: what they do, in what domain, whether
               they own the thing they run (a clinic owner is doctor AND
               owner — multi-role, the profession is never erased)
  continuity — career_continuity_preference: how attached they are to the
               profession they already have. EXPLICIT STATEMENTS ARE
               AUTHORITATIVE — "I don't want to leave medicine" overrides
               every inference downstream, permanently, until they say
               otherwise.
  direction  — ChangeDirection: what they are trying to do with that world
               (grow it, expand it, transform it, leave it).

The candidate relationship classifier (`relationship`) and the ranking
component (`fit`) turn these into opportunity-space structure: an opportunity
is within / adjacent to / outside the person's current domain, and continuity
decides how much that matters. No profession list, no if/else tree — the
domain terms come from what the person actually said."""
from __future__ import annotations

import re

from ..models import DiscoverSession

WORLD_VERSION = "world_v1"

CONTINUITY_PREFERENCES = (
    "preserve_current_profession", "mostly_preserve", "open_to_adjacent",
    "open_to_transform", "actively_wants_switch", "unknown",
)

# words too generic to identify a domain — a candidate is not "within the
# person's world" because both mention "specialist" or "AI"
_GENERIC_TOKENS = {
    "ai", "new", "work", "working", "specialist", "consultant", "consulting",
    "manager", "management", "service", "services", "professional", "senior",
    "lead", "own", "run", "runs", "the", "and", "for", "your", "with",
    "assisted", "augmented", "adoption", "implementation", "workflow",
    "business", "growth", "grow", "practice",
}


def _tokens(*texts) -> set[str]:
    out: set[str] = set()
    for t in texts:
        out |= set(re.findall(r"[a-z]{3,}", str(t or "").lower()))
    return out - _GENERIC_TOKENS


# ---------------- IDENTITY ----------------

def _identity(session: DiscoverSession, profile: dict) -> dict:
    """ProfessionalIdentity from stated facts. Ownership is a SECONDARY role
    beside the profession, never a replacement for it (spec §16)."""
    pc = session.practical_context or {}
    prof = pc.get("professional") or {}
    occupation = (pc.get("current_occupation_title")
                  or (profile.get("current_occupation") or "")).strip()
    domain = (prof.get("domain") or "").strip()
    industries = [str(x) for x in (profile.get("industry") or [])]
    practice_kind = str(pc.get("practice_kind") or "").strip()
    owns = bool(pc.get("runs_own_practice"))
    status = pc.get("current_status")

    sources = []
    if occupation:
        sources.append("stated_occupation")
    if domain:
        sources.append("extracted_domain")
    if owns:
        sources.append("stated_ownership")

    secondary = []
    if owns:
        secondary.append("practice_owner")
    elif status == "founder":
        secondary.append("founder")

    domain_terms = _tokens(occupation, domain, practice_kind,
                           " ".join(industries),
                           " ".join(str(a) for a in (prof.get("activities") or [])))
    known = bool(occupation or domain or practice_kind)
    return {
        "primaryRole": occupation or None,
        "secondaryRoles": secondary,
        "domain": domain or (industries[0] if industries else None),
        "organizationType": practice_kind or None,
        "ownership": ("owner_operator" if owns
                      else "independent" if status in ("freelance",)
                      else "employee" if status == "employed" else None),
        "domainTerms": sorted(domain_terms),
        "known": known,
        "confidence": round(min(0.95, 0.4 + 0.2 * len(sources)), 2) if known else 0.0,
        "sources": sources,
    }


# ---------------- CONTINUITY ----------------

def _continuity(session: DiscoverSession) -> dict:
    """career_continuity_preference — an opportunity-direction variable, not a
    trait. Explicit statements first; ownership is only ever a weak hint."""
    pc = session.practical_context or {}
    stated = pc.get("career_continuity")           # preserve | switch, explicit
    direction = pc.get("_direction_intent")

    if stated == "preserve":
        return {"preference": "preserve_current_profession", "confidence": 0.9,
                "explicit": True, "sources": ["explicit_statement"]}
    if stated == "switch":
        return {"preference": "actively_wants_switch", "confidence": 0.9,
                "explicit": True, "sources": ["explicit_statement"]}
    if direction == "grow_current":
        return {"preference": "mostly_preserve", "confidence": 0.8,
                "explicit": True, "sources": ["stated_direction"]}
    if pc.get("runs_own_practice"):
        # owning the thing you run leans toward keeping it — weakly; only a
        # statement makes it authoritative
        return {"preference": "mostly_preserve", "confidence": 0.45,
                "explicit": False, "sources": ["ownership_inference"]}
    return {"preference": "unknown", "confidence": 0.0,
            "explicit": False, "sources": []}


_PRESERVING = ("preserve_current_profession", "mostly_preserve")


# ---------------- DIRECTION ----------------

def _direction(session: DiscoverSession, continuity: dict) -> dict:
    """ChangeDirection: target + direction + horizon, from stated intent and
    continuity — never from traits (high autonomy is not a wish to switch)."""
    pc = session.practical_context or {}
    stated = pc.get("_direction_intent")
    if continuity["preference"] == "actively_wants_switch":
        return {"target": "new_domain", "direction": "switch", "horizon": "now",
                "confidence": continuity["confidence"], "source": "explicit_statement"}
    if stated == "grow_current" or (
            continuity["preference"] in _PRESERVING and continuity["explicit"]):
        return {"target": "current_profession", "direction": "grow", "horizon": "now",
                "confidence": max(0.8, continuity["confidence"]),
                "source": "stated_direction"}
    if stated == "business":
        return {"target": "unknown", "direction": "transform", "horizon": "next_3_months",
                "confidence": 0.6, "source": "stated_direction"}
    if stated == "job":
        return {"target": "current_profession", "direction": "expand", "horizon": "now",
                "confidence": 0.5, "source": "stated_direction"}
    return {"target": "unknown", "direction": "unknown", "horizon": None,
            "confidence": 0.0, "source": None}


def read(session: DiscoverSession, profile: dict | None = None) -> dict:
    identity = _identity(session, profile or {})
    continuity = _continuity(session)
    return {"version": WORLD_VERSION,
            "known": identity["known"] or continuity["preference"] != "unknown",
            "identity": identity,
            "continuity": continuity,
            "direction": _direction(session, continuity)}


# ---------------- CANDIDATE ↔ WORLD ----------------

def relationship(candidate: dict, world: dict) -> str:
    """domain_relationship (spec §14): where this candidate sits relative to
    the person's current world. Lexical over the person's OWN domain terms —
    deterministic, auditable, and it works for a marine biologist the day
    they show up, because the terms come from what they said."""
    terms = set(world["identity"]["domainTerms"])
    if not terms:
        return "unknown"
    cand_tokens = _tokens(candidate.get("title"),
                          " ".join(candidate.get("searchTerms") or []))
    if cand_tokens & terms:
        return "within_current_domain"
    req = _tokens(" ".join(candidate.get("requiredCapabilities") or []))
    if len(req & terms) >= 1:
        return "adjacent_to_current_domain"
    return "new_domain"


# preference × relationship → fit. Structural, not per-profession: the numbers
# express only "how much does staying inside the current world matter".
_FIT = {
    "preserve_current_profession": {"within_current_domain": 0.95,
                                    "adjacent_to_current_domain": 0.55,
                                    "new_domain": 0.05},
    "mostly_preserve":             {"within_current_domain": 0.9,
                                    "adjacent_to_current_domain": 0.65,
                                    "new_domain": 0.2},
    "open_to_adjacent":            {"within_current_domain": 0.7,
                                    "adjacent_to_current_domain": 0.8,
                                    "new_domain": 0.45},
    "open_to_transform":           {"within_current_domain": 0.55,
                                    "adjacent_to_current_domain": 0.7,
                                    "new_domain": 0.7},
    "actively_wants_switch":       {"within_current_domain": 0.3,
                                    "adjacent_to_current_domain": 0.6,
                                    "new_domain": 0.9},
}


def fit(candidate: dict, world: dict, rel: str | None = None) -> dict:
    """current_world_fit (spec §30): does this opportunity make sense given
    the world this person operates in? Unknown stays unknown — a person who
    told us nothing about their world is not scored as if they had."""
    rel = rel or relationship(candidate, world)
    pref = world["continuity"]["preference"]
    if rel == "unknown" or pref == "unknown":
        return {"value": 0.0, "known": False, "relationship": rel}
    return {"value": _FIT[pref][rel], "known": True, "relationship": rel}


def switch_conflict(candidate_rel: str, world: dict) -> bool:
    """The hard guardrail (spec §22): an explicit wish to preserve the
    profession forbids new-domain opportunities from the top of the list."""
    return (world["continuity"]["explicit"]
            and world["continuity"]["preference"] in _PRESERVING
            and candidate_rel == "new_domain")
