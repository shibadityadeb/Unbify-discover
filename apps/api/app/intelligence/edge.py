"""THE UNBIFY EDGE — the product's signature artifact (spec §8).

Not a personality label. An evidence-backed reading of what repeatedly
appears in this person's journey, which of their assets combine unusually,
what AI changes about that combination, and where the market already pays
for it. Every section is assembled deterministically from signals the system
actually holds — journey dimensions with evidence counts, capabilities with
provenance, stored market postings, the cached opportunity radar. The LLM
writes the NAME and the narrative sentences; it never adds a claim, and the
deterministic composer stands in whenever the model is unavailable.

Combination rarity is MEASURED, not asserted: the share of stored postings
touching any part of the combination that ask for all of it together. Too
few postings → the section says so instead of pretending."""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from ..llm import gateway
from ..models import DiscoverSession, DiscoveryCache, MarketPosting
from ..signals import top_dims
from . import disposition as disposition_svc
from . import market
from . import profile as profile_svc

EDGE_TTL_HOURS = 24
MIN_RARITY_SAMPLE = 30      # postings needed before a rarity claim is honest

# confidence thresholds, published with the artifact
_CONFIDENCE_RULES = (
    ("HIGH", 3, 0.6, 2),       # ≥3 dims at conf ≥0.6 AND ≥2 stated capabilities
    ("MODERATE", 2, 0.45, 1),
    ("LOW", 0, 0.0, 0),
)


def _combination_rarity(db: Session, parts: list[str]) -> dict:
    """Of the stored postings that mention ANY part of this combination, how
    many ask for ALL of it? A low share means the market rarely finds these
    together — measured from rows, never asserted."""
    since = datetime.utcnow() - timedelta(days=365)
    rows = (db.query(MarketPosting)
            .filter(MarketPosting.retrieved_at >= since).limit(2000).all())
    if len(rows) < MIN_RARITY_SAMPLE:
        return {"state": "insufficient",
                "note": f"only {len(rows)} stored postings — not enough to "
                        f"measure how rare this combination is"}
    any_n = sum(1 for p in rows if market.mentions_capability(p, parts))
    if any_n < 20:
        return {"state": "insufficient",
                "note": f"only {any_n} postings touch any part of this "
                        f"combination — not enough to measure rarity"}
    all_n = sum(1 for p in rows
                if all(market.mentions_capability(p, [t]) for t in parts))
    return {"state": "ok", "postingsMentioningAny": any_n,
            "postingsMentioningAll": all_n,
            "togetherSharePct": round(all_n / any_n * 100, 1)}


def _anchor_capabilities(profile: dict) -> list[dict]:
    """The strongest STATED capabilities, preferring distinct types — an
    unusual combination needs parts of different kinds, and an Edge must
    stand on what the person actually said, not on model inference."""
    caps = sorted((c for c in profile.get("capabilities", [])
                   if c.get("provenance") != "inferred"),
                  key=lambda c: -float(c.get("confidence") or 0))
    picked, seen_types = [], set()
    for c in caps:
        if c["type"] not in seen_types:
            picked.append(c)
            seen_types.add(c["type"])
        if len(picked) == 3:
            return picked
    for c in caps:                       # fill from the top if types repeat
        if c not in picked:
            picked.append(c)
        if len(picked) == 3:
            break
    return picked


def _confidence(pattern_dims: list[dict], anchors: list[dict]) -> dict:
    stated = sum(1 for a in anchors if a.get("provenance") != "inferred")
    for label, need_dims, min_conf, need_caps in _CONFIDENCE_RULES:
        strong = sum(1 for d in pattern_dims if d["confidence"] >= min_conf)
        if strong >= need_dims and stated >= need_caps:
            return {"label": label,
                    "basis": f"{strong} journey dimension(s) at confidence "
                             f"≥{min_conf} and {stated} stated capabilit"
                             f"{'ies' if stated != 1 else 'y'}"}
    return {"label": "LOW", "basis": "thin evidence"}


def _fallback_narrative(name_parts: list[str], pattern: dict,
                        combo_parts: list[str], amplifiers: list[str]) -> dict:
    combo = ", ".join(combo_parts[:-1]) + (f" and {combo_parts[-1]}"
                                           if len(combo_parts) > 1 else "")
    return {
        "name": " × ".join(p.title() for p in name_parts[:2]) or "Your Edge",
        "corePatternNarrative": (
            f"Across the journey you kept choosing {pattern['phrase']} — "
            f"{pattern['count']} separate moments point the same way."),
        "combinationNarrative": (
            f"{combo.capitalize()} rarely sit in the same person; "
            f"together they are the shape of how you work."),
        "amplificationNarrative": (
            ("AI can now take over " + ", ".join(amplifiers[:2]) +
             " — which frees this combination to reach further than "
             "one-to-one work.") if amplifiers else
            "AI may let this combination reach further than one-to-one work "
            "— which parts, the radar's evidence will show."),
    }


def derive(db: Session, session: DiscoverSession, force: bool = False) -> dict:
    prof_payload = profile_svc.extract(db, session)
    h = prof_payload["profileHash"]
    if not force:
        row = (db.query(DiscoveryCache)
               .filter_by(session_id=session.id, kind="edge", profile_hash=h)
               .order_by(DiscoveryCache.created_at.desc()).first())
        if row and (datetime.utcnow() - row.created_at).total_seconds() < EDGE_TTL_HOURS * 3600:
            return {**row.payload, "cache": {"hit": True}}

    profile = prof_payload["profile"]
    nature = disposition_svc.read(session)
    anchors = _anchor_capabilities(profile)

    # WHAT REPEATEDLY APPEARS: dimensions with real evidence depth
    pattern_dims = [d for d in top_dims(session, 4, min_confidence=0.4)
                    if d.get("evidence_count", 0) >= 3]
    from ..dimensions import dim_phrase
    core = None
    if pattern_dims:
        d0 = pattern_dims[0]
        core = {"dimension": d0["dim"], "phrase": dim_phrase(d0["dim"], d0["estimate"]),
                "count": d0["evidence_count"], "confidence": round(d0["confidence"], 2)}

    combo_parts = [a["name"] for a in anchors]
    if nature:
        combo_parts.append(nature[0]["phrase"])
    rarity = (_combination_rarity(db, [a["name"] for a in anchors])
              if len(anchors) >= 2 else
              {"state": "insufficient", "note": "fewer than two stated capabilities"})

    # WHAT AI CHANGES: the person's own extracted reads, never invented here
    amplifiers = [str(x) for x in (profile.get("ai_automates") or [])][:3]
    amplified = [str(x) for x in (profile.get("ai_augments") or [])][:3]

    # WHERE THE MARKET ALREADY PAYS: the cached radar, evidence and all
    from . import pipeline
    radar = pipeline.run(db, session)
    top_recs = [{"title": r["title"], "path": r.get("path"),
                 "demand": (r.get("demand") or {}).get("direction", "unknown"),
                 "evidenceState": r.get("evidenceState")}
                for r in (radar.get("recommendations") or [])[:3]]

    confidence = _confidence(pattern_dims, anchors)
    evidence = (
        [{"kind": "journey_signal",
          "note": f"chose toward {dim_phrase(d['dim'], d['estimate'])} "
                  f"across {d['evidence_count']} interactions",
          "confidence": round(d["confidence"], 2)} for d in pattern_dims[:3]]
        + [{"kind": "stated_capability", "note": a["name"],
            "confidence": a["confidence"]} for a in anchors])

    name_parts = ([a["name"] for a in anchors[:2]]
                  or [core["phrase"]] if core else ["your combination"])
    fb = _fallback_narrative(
        name_parts, core or {"phrase": "what you kept coming back to", "count": 0},
        combo_parts, amplifiers)
    out = gateway.generate(db, "edge_naming_v1", {
        "corePattern": core, "combinationParts": combo_parts,
        "aiAutomatesTheirTasks": amplifiers, "aiAugmentsTheirTasks": amplified,
        "topOpportunities": [r["title"] for r in top_recs],
        "rarity": rarity if rarity.get("state") == "ok" else None,
    }) or {}
    narrative = {k: str(out.get(k) or fb[k])[:300]
                 for k in ("name", "corePatternNarrative",
                           "combinationNarrative", "amplificationNarrative")}
    payload = {
        "name": narrative["name"][:60],
        "corePattern": {"narrative": narrative["corePatternNarrative"],
                        "signal": core,
                        "note": None if core else
                        "the journey has not yet surfaced a repeated pattern "
                        "— more interactions sharpen this"},
        "evidence": evidence,
        "unusualCombination": {"parts": combo_parts,
                               "narrative": narrative["combinationNarrative"],
                               "rarity": rarity},
        "aiAmplification": {"narrative": narrative["amplificationNarrative"],
                            "automatable": amplifiers, "amplified": amplified},
        "marketRelevance": {"topOpportunities": top_recs,
                            "note": None if top_recs else
                            "open the opportunity radar to attach market evidence"},
        "confidence": confidence,
        "basis": "llm" if out.get("name") else "deterministic_fallback",
        "computedAt": datetime.utcnow().isoformat() + "Z",
        "cache": {"hit": False},
    }
    db.add(DiscoveryCache(session_id=session.id, kind="edge",
                          profile_hash=h, payload=payload))
    db.flush()
    return payload


def share_card(edge: dict) -> dict:
    """The privacy-safe shareable artifact (§17): the name, one line, and an
    invitation — never answers, dimensions, evidence, or market details."""
    return {"kind": "unbify_edge",
            "name": edge.get("name") or "My UNBIFY Edge",
            "line": (edge.get("corePattern") or {}).get("narrative", "")[:140],
            "invite": "Discover yours."}
