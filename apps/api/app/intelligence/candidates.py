"""OpportunityGenerator: capability profile → candidate opportunities.

Candidates are hypotheses in four types — CAREER, BUSINESS, SKILL, TRANSITION.
The LLM proposes them from the person's actual capabilities; a deterministic
generator composes candidates from the profile when the model is unavailable.
Neither path is allowed to carry market numbers: any demand/growth/salary
figure in a candidate is stripped here, before the evidence layer runs."""
from __future__ import annotations

import re

from sqlalchemy.orm import Session

from ..llm import gateway
from ..models import DiscoverSession
from . import profile as profile_svc

CANDIDATE_TYPES = ("career", "business", "skill", "transition")
_FORBIDDEN_KEYS = {"demand", "growth", "yoy", "salary", "market_size", "postings"}


def _clean(c: dict) -> dict | None:
    if not isinstance(c, dict) or not c.get("title"):
        return None
    ctype = c.get("type") if c.get("type") in CANDIDATE_TYPES else "career"
    return {
        "title": str(c["title"]).strip()[:120],
        "type": ctype,
        # where this hypothesis came from — the canonical catalog or
        # generative discovery; both pass the SAME validation and ranking
        "origin": (str(c.get("origin"))[:60]
                   if str(c.get("origin", "")).startswith("canonical:")
                   else "generated"),
        "requiredCapabilities": [str(x).lower().strip()[:60]
                                 for x in (c.get("required_capabilities") or c.get("requiredCapabilities") or [])][:12],
        "whyFromProfile": str(c.get("why_from_profile") or c.get("whyFromProfile") or "")[:300],
        # structural work assessment, 0..1 — hypothesis, labeled as such downstream
        "aiLeverage": max(0.0, min(1.0, float(c.get("ai_leverage") or c.get("aiLeverage") or 0.5))),
        "automationRisk": max(0.0, min(1.0, float(c.get("automation_risk") or c.get("automationRisk") or 0.5))),
        "humanAdvantage": max(0.0, min(1.0, float(c.get("human_advantage") or c.get("humanAdvantage") or 0.5))),
        "searchTerms": [str(x).strip()[:80] for x in (c.get("search_terms") or c.get("searchTerms") or [])][:4],
        "steps": [str(x).strip()[:80] for x in (c.get("steps") or [])][:4],
        # internal opportunity-shape ontology (spec §15) — never shown to users
        "shape": (str(c.get("shape")).strip()[:40] or None) if c.get("shape") else None,
        # no market claims survive generation, whatever the model returned
        **{},
    }


def _dedupe(cands: list[dict]) -> list[dict]:
    seen, out = set(), []
    for c in cands:
        key = c["title"].lower()
        if key not in seen:
            seen.add(key)
            out.append(c)
    return out


def _profile_tokens(profile: dict, caps: list[str]) -> set[str]:
    """Lowercase word tokens from everything the person can do or leans
    toward — capabilities plus stated interests and AI exposure, so direction
    signals ("reads about AI") count alongside skills."""
    tokens: set[str] = set()
    texts = list(caps)
    for key in ("interests", "ai_experience", "career_goals", "tasks_performed",
                "technical_skills", "domain_knowledge"):
        texts.extend(str(x) for x in (profile.get(key) or []))
    for t in texts:
        tokens |= set(re.findall(r"[a-z]{2,}", str(t).lower()))
    return tokens


def _emerging_candidates(profile: dict, caps: list[str],
                         emerging: list[dict]) -> list[dict]:
    """Candidates at the intersection of this profile and categories the live
    market is already naming. A cluster only becomes a candidate when the
    person's own profile reaches into it — the category comes from observed
    postings, never from a stored list."""
    out = []
    tokens = _profile_tokens(profile, caps)
    if not tokens:
        return out
    for c in emerging[:8]:
        ctoks = set(str(c.get("cluster") or "").split())
        shared = sorted(ctoks & tokens)
        title = c.get("canonicalTitle")
        if not shared or not title:
            continue
        out.append(_clean({
            "title": str(title).title(), "type": "career",
            "required_capabilities": caps[:4] + shared[:3],
            "why_from_profile": ("An emerging category employers are already naming, "
                                 f"and their {', '.join(shared[:2])} side reaches directly into it."),
            "ai_leverage": 0.7, "automation_risk": 0.35, "human_advantage": 0.6,
            "search_terms": [str(title).lower()],
        }))
    return [c for c in out if c][:3]


# canonical pathway types → candidate types; business shapes stay gated on
# the person's stated entrepreneurial intent (a hard constraint semantics
# can never override). Covers BOTH vocabularies that write Opportunity rows:
# the seed catalog's four and world/matching's pathway potentials — an
# unmapped pathway must not silently bypass the intent gate as "career".
_PATHWAY_TO_TYPE = {"career": "career", "consulting": "business",
                    "entrepreneurship": "business", "builder": "transition",
                    "employment": "career", "specialization": "career",
                    "practice_ownership": "business", "business_ownership": "business",
                    "freelancing": "business", "contracting": "business",
                    "problem_business": "business", "advisory": "business",
                    "training": "skill", "independent_tutoring": "business",
                    "product_building": "transition", "part_time": "career",
                    "project_leadership": "career", "quality_path": "career",
                    "inspection": "career", "operations_transition": "career"}


def _canonical_candidates(db: Session, session: DiscoverSession,
                          profile: dict, limit: int = 3) -> list[dict]:
    """Hybrid retrieval (V2 §18): structured catalog opportunities whose dim
    preferences this journey's MEASURED state supports, passed through the
    catalog's own hard filters, then normalized into the same candidate
    shape and ranked by the same pipeline. The catalog proposes — evidence
    still decides; the generative path remains alongside."""
    try:
        from ..opportunities import retrieve_candidates
        rows = retrieve_candidates(db, session)
    except Exception:
        return []
    dims = session.dimensions or {}
    intent = profile.get("entrepreneurial_intent", "none")
    scored = []
    for o in rows:
        ctype = _PATHWAY_TO_TYPE.get(o.pathway_type, "career")
        if ctype == "business" and intent == "none":
            continue
        fit = total_w = 0.0
        for dim, w in (o.preferred_features or {}).items():
            d = dims.get(dim, {})
            fit += d.get("estimate", 0.0) * d.get("confidence", 0.0) * w
            total_w += abs(w)
        fit = fit / total_w if total_w else 0.0
        if fit > 0.05:                     # measured support, not a default
            scored.append((fit, o, ctype))
    out = []
    for fit, o, ctype in sorted(scored, key=lambda x: -x[0])[:limit]:
        out.append(_clean({
            "title": o.title, "type": ctype, "origin": f"canonical:{o.id}",
            "required_capabilities": [str(g).lower() for g in (o.skill_gaps or [])][:8],
            "why_from_profile": (o.value_proposition or o.description or "")[:280]
                                or "a catalog path your measured leanings support",
            "ai_leverage": float(o.ai_leverage_score or 0.5),
            "automation_risk": 0.5, "human_advantage":
                float(o.human_differentiation_score or 0.5),
            "search_terms": [o.title.lower()],
        }))
    return [c for c in out if c]


def _growth_candidates(add, profile: dict, world: dict, top: list[str]) -> None:
    """Domain-neutral GROWTH SHAPES (spec §24-25): the same shapes apply to a
    clinic, a law firm, a studio, a restaurant — parameterized by the person's
    own world, never a profession lookup. Emitted whenever the current world
    is known and switching is not the stated direction."""
    ident = world["identity"]
    dom = (ident["primaryRole"] or ident["domain"] or "").strip()
    org = (ident["organizationType"] or "practice").strip()
    owner = ident["ownership"] == "owner_operator"
    if not dom and not ident["organizationType"]:
        return
    label = dom or org
    add(f"Grow the {org}: capacity, clients and outcomes",
        "business" if owner else "career",
        top[:4] + ["service design", "client experience", "operations"],
        f"Their {label} expertise is the asset — growth means more of the work "
        "they already do well, reaching more people.",
        0.45, 0.3, 0.85, [f"{label} practice growth", f"{org} management"],
        shape="practice_growth")
    add(f"{label.title()} operations and workflow improvement",
        "skill", top[:3] + ["operations", "process improvement", "delegation"],
        "The fastest growth in an existing operation usually comes from fixing "
        "how the work flows, not from working more hours.",
        0.5, 0.3, 0.75, [f"{label} operations"], shape="operational_improvement")
    add(f"Expanded {label} services",
        "business" if owner else "career",
        top[:4] + ["service design", "client relationships"],
        "People who already trust their work are the easiest people to serve "
        "more deeply — adjacent services inside the same world.",
        0.4, 0.3, 0.85, [f"{label} services"], shape="service_expansion")
    add(f"Building the {org} team: hiring and delegation",
        "skill", top[:3] + ["hiring", "delegation", "leadership"],
        "Growth past one person's hours means other people carrying the "
        "repeatable parts — a leadership move inside the same profession.",
        0.35, 0.25, 0.85, [f"{label} team building"], shape="team_building")
    add(f"Deeper specialization in {label}",
        "career", top[:4] + ["advanced " + (top[0] if top else label)],
        "Depth compounds: the narrower the expertise, the fewer the "
        "substitutes, and the more the same hours are worth.",
        0.4, 0.25, 0.85, [f"{label} specialist"], shape="specialization")
    add(f"Technology-enabled {label} {org}",
        "transition", top[:4] + ["technology adoption"],
        f"The same {label} work, with technology carrying the repeatable "
        "parts — an upgrade to the current world, not an exit from it.",
        0.6, 0.3, 0.75, [f"{label} technology"], shape="technology_enablement")


def _fallback_candidates(db: Session, session: DiscoverSession, profile: dict,
                         emerging: list[dict] | None = None,
                         world: dict | None = None) -> list[dict]:
    """Model unavailable: compose candidates FROM the profile's own contents.
    Templates are parameterized by what this person can do — never a lookup
    from occupation to a stored recommendation list. The ontology contributes
    only documented adjacency edges, as reference. The person's CURRENT WORLD
    decides which template families run at all: growth shapes for a known
    world unless they said they want out; AI templates only where the profile
    itself supports them (spec §26 — tech is conditional, never a default)."""
    from . import current_world as world_svc
    caps = profile_svc.capability_names(profile)
    if not caps:
        caps = [str(t).lower() for t in profile.get("tasks_performed") or []][:6]
    occupation = (profile.get("current_occupation") or "").strip()
    industries = profile.get("industry") or []
    domain = industries[0] if industries else (occupation or (caps[0] if caps else ""))
    intent = profile.get("entrepreneurial_intent", "none")
    world = world or world_svc.read(session, profile)
    preference = world["continuity"]["preference"]
    preserving = (preference in ("preserve_current_profession", "mostly_preserve")
                  or world["direction"]["direction"] == "grow")
    switching = preference == "actively_wants_switch"
    tech_evidence = bool(profile.get("technical_skills")
                         or profile.get("ai_experience")
                         or (session.practical_context or {}).get("works_with_software"))
    out: list[dict] = []

    def add(title, ctype, req, why, lev, risk, human, terms, steps=(), shape=None):
        out.append(_clean({"title": title, "type": ctype, "required_capabilities": req,
                           "why_from_profile": why, "ai_leverage": lev,
                           "automation_risk": risk, "human_advantage": human,
                           "search_terms": terms, "steps": list(steps),
                           "shape": shape}))

    top = caps[:6]
    if not switching and world["identity"]["known"]:
        _growth_candidates(add, profile, world, top)
    # AI-shaped templates are CONDITIONAL: on evidence of technical work, or
    # on an openness to changing worlds — never the default for everyone
    if domain and (tech_evidence or not preserving):
        add(f"{domain.title()} AI Implementation Specialist", "career",
            top[:4] + ["ai workflow design", "stakeholder communication"],
            f"Puts existing {domain} knowledge in charge of how AI actually gets used there.",
            0.85, 0.25, 0.8, [f"{domain} AI", f"AI implementation {domain}"],
            shape="technology_enablement")
        add(f"AI-assisted {domain} practice", "transition",
            top[:5] + ["ai tools"],
            f"The same {domain} work, run with AI doing the repeatable parts.",
            0.8, 0.3, 0.75, [f"AI {domain}", f"{domain} automation"],
            (occupation or domain, f"AI-augmented {domain}", f"{domain} AI specialist"),
            shape="technology_enablement")
    if (tech_evidence or not preserving):
        for cap in top[:3]:
            add(f"{cap.title()} + AI workflow design", "skill",
                [cap, "ai workflow design", "prompting", "evaluation"],
                f"Their strongest capability, {cap}, is the part AI amplifies rather than replaces.",
                0.85, 0.2, 0.7, [f"{cap} AI"], shape="technology_enablement")
            break     # one skill candidate is enough from the fallback
    if intent in ("active", "operating", "curious") and (tech_evidence or not preserving):
        add(f"{(domain or 'niche').title()} automation service", "business",
            top[:4] + ["customer discovery", "automation design"],
            "Businesses in their own field pay to have repeatable work automated by "
            "someone who already understands it.",
            0.9, 0.2, 0.8, [f"{domain} automation service", f"{domain} AI consulting"],
            shape="adjacent_business")
        add(f"AI adoption consulting for {domain or 'small businesses'}", "business",
            top[:3] + ["technical consulting", "teaching"],
            "Domain insiders are who operators trust to tell them what AI is actually for.",
            0.85, 0.2, 0.85, [f"{domain} AI consultant", "AI adoption consulting"],
            shape="adjacent_business")
    out.extend(_emerging_candidates(profile, top, emerging or []))
    # documented adjacency edges from the reference taxonomy (never a
    # recommendation table — an edge only proposes, evidence still decides)
    try:
        from ..world import ontology
        from ..models import WIOccupationTransition, WIOccupation
        res = ontology.resolve_user_occupation(db, session)
        for c in (res.get("candidates") or [])[:1]:
            edges = (db.query(WIOccupationTransition)
                     .filter_by(from_occupation_id=c["occupationId"]).all())
            for e in edges[:4]:
                target = db.get(WIOccupation, e.to_occupation_id)
                if target:
                    add(target.preferred_label, "career",
                        top[:5], e.evidence_note or "a documented adjacent move",
                        0.6, 0.4, 0.6, [target.preferred_label.lower()])
    except Exception:
        pass
    return _dedupe([c for c in out if c])


def generate(db: Session, session: DiscoverSession, profile_payload: dict,
             emerging: list[dict] | None = None,
             nature: list[dict] | None = None,
             world: dict | None = None) -> dict:
    from . import current_world as world_svc
    from . import disposition as disposition_svc
    profile = profile_payload["profile"]
    world = world or world_svc.read(session, profile)
    out = gateway.generate(db, "opportunity_generation_v1", {
        "profile": profile,
        # THE WORLD THE PERSON ALREADY OPERATES IN (spec §23/§46): profession,
        # ownership, stated continuity and direction — the generation
        # substrate must contain it, or the model loses domain context and
        # proposes exits to people who never asked for one
        "current_world": {
            "identity": {k: world["identity"][k] for k in
                         ("primaryRole", "secondaryRoles", "domain",
                          "organizationType", "ownership")},
            "careerContinuity": {"preference": world["continuity"]["preference"],
                                 "explicit": world["continuity"]["explicit"]},
            "changeDirection": {"target": world["direction"]["target"],
                                "direction": world["direction"]["direction"]},
        },
        # observed live-market categories, offered as context — the model may
        # propose intersections with them but a candidate still carries no
        # market numbers of its own
        "emerging_market_categories": [
            {"title": c.get("canonicalTitle") or c.get("cluster")}
            for c in (emerging or [])[:8]],
        # the journey's read of how this person works — plain leanings, so the
        # shape of what gets proposed fits the person, not just their skills
        "person_nature": disposition_svc.nature_summary(nature or []),
        "note": ("generate candidates only; a separate layer validates against "
                 "market data. Respect current_world: when careerContinuity is "
                 "preserve_current_profession or mostly_preserve, candidates "
                 "must grow or extend the person's existing profession and "
                 "domain — never propose leaving it"),
    })
    canonical = _canonical_candidates(db, session, profile)
    if out and isinstance(out.get("candidates"), list):
        cands = _dedupe([c for c in (_clean(x) for x in out["candidates"]) if c])
        if cands:
            # the profile ∩ emerging-market intersection must survive even when
            # the model under-proposes it — composed, deduped, never forced —
            # and canonical catalog retrieval rides alongside (hybrid, V2)
            caps = profile_svc.capability_names(profile)
            cands = _dedupe(cands + _emerging_candidates(profile, caps[:6],
                                                         emerging or [])
                            + canonical)
            return {"candidates": cands[:14], "basis": "llm"}
    return {"candidates": _dedupe(
                _fallback_candidates(db, session, profile, emerging, world)
                + canonical)[:14],
            "basis": "deterministic_fallback"}
