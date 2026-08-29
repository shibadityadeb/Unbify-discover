"""RecommendationExplainer: words for numbers that already exist. The LLM
restates the computed score, overlap and evidence in plain language; the
fallback composes the same explanation directly from the data. Neither path
may introduce a number the pipeline did not compute."""
from __future__ import annotations

from sqlalchemy.orm import Session

from ..llm import gateway


# V5 §23: the first experiment follows the OPPORTUNITY SHAPE, not a generic
# two-hours template. Shape templates are profession-free; the person's own
# domain gives them their meaning.
_SHAPE_STEPS = {
    "practice_growth": ("Write down where growth is actually constrained right now "
                        "— hours, capacity, clients, or referrals — and name the "
                        "single binding constraint."),
    "operational_improvement": ("Map one recurring workflow end to end and mark its "
                                "single biggest friction point."),
    "service_expansion": ("List the three requests people already bring you that "
                          "you currently turn away — one of them is the expansion."),
    "team_building": ("Write the one-page description of the first piece of work "
                      "you would hand to someone else."),
    "specialization": ("Go through your recent work and identify the cases where "
                       "you created unusual value — what do they have in common?"),
    "technology_enablement": ("Pick one repetitive workflow where a tool could "
                              "assist without replacing your judgment, and run it "
                              "on one real case."),
    "adjacent_business": ("Find two people who already pay for this kind of help "
                          "and ask what they paid and what annoyed them."),
    "new_revenue_stream": ("Price the smallest sellable version of this and offer "
                           "it to one person who already trusts your work."),
    "leadership": ("Take one decision you currently escalate or absorb, and make "
                   "it explicitly — write down what you decided and why."),
    "teaching": ("Teach one session of what you know to one real learner and ask "
                 "for blunt feedback."),
    "advisory": ("Offer one structured hour of advice to someone facing the "
                 "problem you know best, and notice what they ask."),
    "career_transition": ("Run one low-risk validation: spend a day shadowing or "
                          "interviewing someone already doing this."),
    "domain_switch": ("Run one low-risk validation: spend a day shadowing or "
                      "interviewing someone already doing this."),
}


def _first_step(rec: dict, gap: str | None) -> str:
    step = _SHAPE_STEPS.get(rec.get("shape") or "")
    if step:
        return step
    if gap:
        return (f"Spend two hours this week closing the {gap} gap on a real "
                f"example of your own work.")
    return "Give this two honest hours this week: sketch the first concrete step."


def _fallback(rec: dict) -> dict:
    match = rec.get("skillOverlap") or {}
    have = ", ".join((match.get("have") or match.get("transferable") or [])[:3])
    gap = match.get("largestGap")
    demand = rec.get("demand") or {}
    ev = rec.get("evidence") or []
    market_bits = []
    if demand.get("direction") not in (None, "unknown"):
        market_bits.append(f"official readings put demand {demand['direction']}")
    if demand.get("livePostings"):
        market_bits.append(f"{demand['livePostings']} live postings observed")
    disp = rec.get("dispositionFit") or {}
    nature_bit = ""
    for d in disp.get("drivers") or []:
        if d.get("direction") == "supports" and d.get("phrase"):
            nature_bit = f" It also fits how you work — you lean toward {d['phrase']}."
            break
    else:
        for d in disp.get("drivers") or []:
            if d.get("direction") == "conflicts" and d.get("phrase"):
                nature_bit = (" One honest tension: this shape pulls against "
                              f"your leaning toward {d['phrase']}.")
                break
    return {
        "whyFitsYou": (f"You already hold {int((match.get('overall') or 0) * 100)}% of what this "
                       f"needs{' — notably ' + have if have else ''}.{nature_bit}"),
        "whatToLearn": (f"The largest gap is {gap}." if gap
                        else "No major capability gap showed up against your profile."),
        "whyMarketMoves": ("; ".join(market_bits).capitalize() + "."
                           if market_bits else
                           "Market evidence is currently insufficient — treat this as a "
                           "capability match, not a demand claim."),
        "firstStep": _first_step(rec, gap),
        "basis": "deterministic_fallback",
        "evidenceSources": sorted({e.get("source") for e in ev if e.get("source")}),
    }


def explain(db: Session, rec: dict, nature: list[dict] | None = None) -> dict:
    out = gateway.generate(db, "recommendation_explain_v1", {
        "title": rec.get("title"), "type": rec.get("type"),
        "score": rec.get("score"), "skillOverlap": rec.get("skillOverlap"),
        "impact": rec.get("impact"), "demand": rec.get("demand"),
        "evidence": rec.get("evidence"),
        "personNature": [d.get("phrase") for d in (nature or [])[:8]],
        "dispositionFit": rec.get("dispositionFit"),
        # the V3 why-you/why-this/why-now substrate: named fit components,
        # never one opaque score
        "fitVector": rec.get("fitVector"),
    })
    fb = _fallback(rec)
    if out and out.get("whyFitsYou"):
        return {**fb, **{k: str(out.get(k))[:400] for k in
                         ("whyFitsYou", "whatToLearn", "whyMarketMoves", "firstStep")
                         if out.get(k)}, "basis": "llm"}
    return fb
