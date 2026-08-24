"""DispositionReader: the journey's human-state analysis (43 dimensions,
estimate -1..1 with confidence) applied to recommendations. The journey spent
its whole arc estimating how this person actually works — autonomy vs
direction, risk vs stability, building vs designing. This module turns those
stored estimates into a deterministic fit signal per candidate: arithmetic
over what the journey measured, weighted by its own confidence. No LLM sets
any number here; low-confidence dimensions simply don't count."""
from __future__ import annotations

from ..dimensions import DIMENSIONS, dim_phrase

MIN_CONFIDENCE = 0.4
MIN_ESTIMATE = 0.2

# Which measured leanings support (+1) or conflict with (-1) each candidate
# type. These are structural readings of the WORK SHAPE (running a business
# needs risk appetite and asking for money; a staged transition needs
# tolerance for ambiguity) — not per-occupation opinions.
TYPE_AFFINITY: dict[str, dict[str, int]] = {
    "business": {"autonomy": 1, "initiative": 1, "risk_tolerance": 1,
                 "sales_comfort": 1, "revenue_ambition": 1,
                 "ambiguity_tolerance": 1, "stability": -1, "income_urgency": -1},
    "career": {"stability": 1, "income_urgency": 1, "planning": 1, "mastery": 1},
    "transition": {"adaptability": 1, "ambiguity_tolerance": 1, "exploration": 1,
                   "persistence": 1, "income_urgency": -1},
    "skill": {"mastery": 1, "exploration": 1, "adaptability": 1,
              "time_availability": 1},
}


def read(session) -> list[dict]:
    """The dimensions the journey actually established: confident enough and
    pronounced enough to act on, phrased the way the reveal phrases them."""
    dims = session.dimensions or {}
    out = []
    for name, v in dims.items():
        if name not in DIMENSIONS or not isinstance(v, dict):
            continue
        est = float(v.get("estimate") or 0)
        conf = float(v.get("confidence") or 0)
        if conf < MIN_CONFIDENCE or abs(est) < MIN_ESTIMATE:
            continue
        out.append({"dimension": name, "family": DIMENSIONS[name]["family"],
                    "estimate": round(est, 2), "confidence": round(conf, 2),
                    "phrase": dim_phrase(name, est)})
    return sorted(out, key=lambda d: -(d["confidence"] * abs(d["estimate"])))[:16]


def fit(candidate: dict, dims: list[dict]) -> dict:
    """0..1 agreement between how this person works and what this candidate's
    shape asks of them. Confidence-weighted mean of estimate × direction for
    the type-relevant dimensions, plus one cross term: the person's measured
    ai_leverage/adaptability leaning against the candidate's structural
    aiLeverage. Returns known=False (and contributes nothing) when the journey
    established too little to say."""
    affinity = TYPE_AFFINITY.get(candidate.get("type") or "career", {})
    by_name = {d["dimension"]: d for d in dims}
    num = den = 0.0
    drivers = []
    for dim_name, direction in affinity.items():
        d = by_name.get(dim_name)
        if not d:
            continue
        s = d["estimate"] * direction
        num += d["confidence"] * s
        den += d["confidence"]
        drivers.append({"dimension": dim_name, "phrase": d["phrase"],
                        "direction": "supports" if s >= 0 else "conflicts",
                        "weight": round(abs(d["confidence"] * s), 3)})
    # ai-era cross term: a person measured as thriving on new tools fits
    # high-aiLeverage work; one measured toward a steady craft fits it less
    cand_lev = float(candidate.get("aiLeverage") or 0.5)
    for dim_name in ("ai_leverage", "adaptability"):
        d = by_name.get(dim_name)
        if not d:
            continue
        s = d["estimate"] * (2 * cand_lev - 1)
        num += d["confidence"] * s
        den += d["confidence"]
        drivers.append({"dimension": dim_name, "phrase": d["phrase"],
                        "direction": "supports" if s >= 0 else "conflicts",
                        "weight": round(abs(d["confidence"] * s), 3)})
    if den == 0:
        return {"value": 0.0, "known": False, "drivers": []}
    raw = num / den                      # -1..1
    return {"value": round((raw + 1) / 2, 3), "known": True,
            "drivers": sorted(drivers, key=lambda x: -x["weight"])[:3]}


def nature_summary(dims: list[dict]) -> list[dict]:
    """Compact person-nature payload for LLM inputs: plain leanings with how
    established each one is — never raw scores for the model to re-judge."""
    return [{"leaning": d["phrase"], "family": d["family"],
             "strength": round(d["confidence"] * abs(d["estimate"]), 2)}
            for d in dims[:12]]
