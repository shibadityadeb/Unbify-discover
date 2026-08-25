"""RecommendationRanker: a deterministic, reproducible score. The weights live
here as configuration; the same inputs always produce the same score, and the
full component breakdown ships with every recommendation so the ranking can be
audited. The LLM explains scores — it never sets them."""
from __future__ import annotations

WEIGHTS = {
    "skillOverlap": 0.14,
    "marketDemand": 0.11,
    "yoyGrowth": 0.07,
    "aiLeverage": 0.07,
    "humanAdvantage": 0.07,
    "transitionFeasibility": 0.06,
    "emergingAlignment": 0.06,
    "dispositionFit": 0.07,
    "semanticFit": 0.06,
    "intentFit": 0.07,
    "readinessFit": 0.05,
    "leverageFit": 0.05,
    "economic": 0.04,
    # V4: does this opportunity make sense in the world the person already
    # operates in, given how much of that world they want to keep?
    "currentWorldFit": 0.08,
}

_DIFFICULTY = {"low": 1.0, "medium": 0.65, "high": 0.35, "very high": 0.15}


def components(match: dict, impact_read: dict, demand: dict, live: dict,
               emerging: dict | None = None,
               disposition: dict | None = None,
               semantic_fit: float | None = None,
               intent: dict | None = None,
               readiness: dict | None = None,
               leverage: dict | None = None,
               current_world: dict | None = None) -> dict:
    """Each component normalized to 0..1 from actual computed inputs. A
    component without evidence contributes 0 and says so — it never borrows a
    made-up middle value."""
    sig = demand.get("officialSignal") or {}
    market_demand = 0.0
    market_demand_known = bool(sig) or demand.get("livePostings", 0) > 0
    if sig.get("confidence", 0) >= 0.4:
        market_demand = float(sig["value"])
    elif demand.get("livePostings", 0) >= 20:
        market_demand = 0.5
    elif demand.get("livePostings", 0) >= 5:
        market_demand = 0.3

    yoy = 0.0
    yoy_known = False
    for entry in (live.get("windows") or {}).values():
        if entry.get("state") == "ok":
            yoy = max(yoy, min(1.0, 0.5 + entry["pct"] / 100))
            yoy_known = True
    if not yoy_known:
        # official projection growth stands in when live history is absent
        for e in (demand.get("officialGrowthPcts") or []):
            yoy = max(yoy, min(1.0, 0.5 + e / 100))
            yoy_known = True

    salary = live.get("salary") or {}
    economic = 0.0
    if salary.get("median"):
        economic = min(1.0, float(salary["median"]) / 150000)

    emerging = emerging or {}
    disposition = disposition or {}
    return {
        "skillOverlap": float(match.get("overall") or 0),
        "marketDemand": round(market_demand, 3),
        "marketDemandKnown": market_demand_known,
        "yoyGrowth": round(yoy, 3) if yoy_known else 0.0,
        "yoyKnown": yoy_known,
        "aiLeverage": float(impact_read.get("aiLeverage") or 0),
        "humanAdvantage": float(impact_read.get("humanAdvantage") or 0),
        "transitionFeasibility": _DIFFICULTY.get(match.get("transitionDifficulty"), 0.35),
        "emergingAlignment": round(float(emerging.get("alignment") or 0), 3),
        "emergingKnown": bool(emerging.get("clustersAvailable")),
        "dispositionFit": round(float(disposition.get("value") or 0), 3),
        "dispositionKnown": bool(disposition.get("known")),
        "semanticFit": round(float(semantic_fit), 3) if semantic_fit is not None else 0.0,
        "semanticKnown": semantic_fit is not None,
        "intentFit": round(float((intent or {}).get("value") or 0), 3),
        "intentKnown": bool((intent or {}).get("known")),
        "readinessFit": round(float((readiness or {}).get("value") or 0), 3),
        "readinessKnown": bool((readiness or {}).get("known")),
        "leverageFit": round(float((leverage or {}).get("value") or 0), 3),
        "leverageKnown": bool((leverage or {}).get("known")),
        "economic": round(economic, 3),
        "economicKnown": bool(salary.get("median")),
        "currentWorldFit": round(float((current_world or {}).get("value") or 0), 3),
        "currentWorldKnown": bool((current_world or {}).get("known")),
        "domainRelationship": (current_world or {}).get("relationship"),
    }


# components that can honestly be absent, and the flag that says whether the
# evidence behind them exists. A component always present has no flag.
_KNOWN_FLAG = {
    "marketDemand": "marketDemandKnown",
    "yoyGrowth": "yoyKnown",
    "economic": "economicKnown",
    "emergingAlignment": "emergingKnown",
    "dispositionFit": "dispositionKnown",
    "semanticFit": "semanticKnown",
    "intentFit": "intentKnown",
    "readinessFit": "readinessKnown",
    "leverageFit": "leverageKnown",
    "currentWorldFit": "currentWorldKnown",
}


def score(comps: dict, weights: dict | None = None) -> dict:
    """Weighted mean over the components whose evidence EXISTS, renormalized
    to that coverage. A role too new for official statistics is not scored as
    if the missing statistic said zero — the score covers what is known, and
    the breakdown says exactly how much that is."""
    w = weights or WEIGHTS
    known = {k: bool(comps.get(_KNOWN_FLAG[k], False)) if k in _KNOWN_FLAG else True
             for k in w}
    covered = sum(w[k] for k in w if known[k])
    total = sum(w[k] * float(comps.get(k) or 0) for k in w if known[k])
    return {"score": round(total / covered * 100) if covered else 0,
            "weights": w,
            "components": {k: comps.get(k) for k in w},
            "coverage": {
                "scoredOn": sorted(k for k in w if known[k]),
                "unscored": sorted(k for k in w if not known[k]),
                "weightCovered": round(covered, 2),
            },
            "notes": [n for n in (
                None if known["marketDemand"] else "demand component: no official signal and no live postings",
                None if comps.get("yoyKnown") else "growth component: insufficient historical data",
                None if comps.get("economicKnown") else "economic component: no salary evidence",
                None if comps.get("emergingKnown") else "emerging component: no live cluster observations",
                None if comps.get("dispositionKnown") else "disposition component: journey established too little to use",
                None if comps.get("semanticKnown") else "semantic component: embeddings unavailable — lexical evidence only",
                None if comps.get("intentKnown") else "intent component: no stated or evidenced intent yet",
                None if comps.get("readinessKnown") else "readiness component: economics not yet measured",
                None if comps.get("leverageKnown") else "leverage component: no established assets yet",
                None if comps.get("currentWorldKnown") else "current-world component: profession or continuity not yet established",
            ) if n]}
