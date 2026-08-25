"""OPPORTUNITY SPACES (V5) — the structural answer to two different questions:

  "Where is the opportunity from the position this person already holds?"
  "Which possible future is worth exploring?"

Every candidate belongs to one of three spaces, derived from its
domain_relationship to the person's CURRENT WORLD:

  currentWorld — improve / grow / expand / leverage what already exists
  adjacent     — reachable extensions of the current world
  newWorld     — futures that require leaving the current world

The SELECTOR decides how much each space matters for THIS person — from
continuity, direction and their confidence, never from profession. The
ELIGIBILITY gate runs BEFORE ranking: a candidate that requires a career
transition against an explicit wish to preserve the profession is rejected
with a recorded reason — semantic similarity, AI leverage and market demand
are never consulted, so they can never override the person's stated world
(spec §36). New-world candidates that don't *require* a transition stay
visible, but only ever in the exploration space — curiosity is honored,
primacy is not negotiable (spec §10)."""
from __future__ import annotations

SPACES = ("currentWorld", "adjacent", "newWorld")

_REL_TO_SPACE = {
    "within_current_domain": "currentWorld",
    "adjacent_to_current_domain": "adjacent",
    "new_domain": "newWorld",
}

# continuity preference → how strongly each space is supported. Structural
# numbers about continuity itself — no profession appears here, ever.
_WEIGHTS = {
    "preserve_current_profession": {"currentWorld": 0.70, "adjacent": 0.22, "newWorld": 0.08},
    "mostly_preserve":             {"currentWorld": 0.55, "adjacent": 0.30, "newWorld": 0.15},
    "open_to_adjacent":            {"currentWorld": 0.40, "adjacent": 0.40, "newWorld": 0.20},
    "open_to_transform":           {"currentWorld": 0.25, "adjacent": 0.35, "newWorld": 0.40},
    "actively_wants_switch":       {"currentWorld": 0.10, "adjacent": 0.30, "newWorld": 0.60},
    "unknown":                     {"currentWorld": 1 / 3, "adjacent": 1 / 3, "newWorld": 1 / 3},
}

# shapes that BY DEFINITION require leaving the current professional identity
TRANSITION_SHAPES = {"career_transition", "domain_switch"}


def space_of(relationship: str | None) -> str | None:
    """None when the relationship is unknown — an unassessed candidate is
    never forced into a space it hasn't earned."""
    return _REL_TO_SPACE.get(relationship or "")


def select(world: dict) -> dict:
    """Dynamic space weights for this person. Direction refines continuity:
    someone whose stated direction is growth but whose continuity was never
    asked leans current-world without being locked there."""
    pref = world["continuity"]["preference"]
    direction = world["direction"]["direction"]
    key = pref
    if pref == "unknown" and direction == "grow":
        key = "mostly_preserve"
    elif pref == "unknown" and direction == "switch":
        key = "open_to_transform"
    weights = dict(_WEIGHTS.get(key, _WEIGHTS["unknown"]))
    primary = max(weights, key=weights.get) if key != "unknown" else None
    return {"weights": weights, "primary": primary,
            "basis": {"continuity": pref, "direction": direction,
                      "explicit": world["continuity"]["explicit"]}}


def requires_transition(candidate: dict, relationship: str | None) -> bool:
    """Does pursuing this candidate REQUIRE leaving the current professional
    identity? Shape first (transition is a shape, not a title); a staged
    'transition'-type move into a new domain counts too."""
    if (candidate.get("shape") or "") in TRANSITION_SHAPES:
        return True
    return candidate.get("type") == "transition" and relationship == "new_domain"


def eligibility(candidate: dict, relationship: str | None, world: dict) -> dict:
    """Stage-1 gate, BEFORE any scoring. Explicit statements are hard
    constraints: nothing downstream — semantic fit, AI leverage, demand —
    is consulted, so nothing downstream can override (spec §33, §36-37)."""
    cont = world["continuity"]
    explicit_preserve = (cont["explicit"] and
                         cont["preference"] in ("preserve_current_profession",
                                                "mostly_preserve"))
    if explicit_preserve and requires_transition(candidate, relationship):
        return {"eligible": False,
                "reason": "requires a career transition, which conflicts with the "
                          "stated wish to preserve the current profession"}
    return {"eligible": True, "reason": None}
