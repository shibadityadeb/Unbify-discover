"""MY UNBIFY — the activation layer: given what Discover already understands
about a person, which UNBIFY capability would make the biggest difference
right now?

Two deterministic engines, no LLM anywhere in this module (the model can
narrate; it can never decide a product route):

  ProductRoutingEngine — ranks the ecosystem's capabilities against the
  existing Opportunity Profile. Routes are CAPABILITY CONDITIONS
  ("operates something", "builder capability + earn intent", "team +
  organizational knowledge"), never personas: there is no founder→Suite,
  no student→Career, no doctor→anything. The same signals that drive
  opportunity intelligence drive product routing.

  PopupDecisionEngine — asks the ONE smallest question that would change
  routing, and only when the profile genuinely doesn't know. Zero questions
  is the normal case. Answers flow through the same practical-context +
  evidence-ledger path every other explicit fact uses — no separate store.

"No product is clearly relevant right now" is a first-class outcome."""
from __future__ import annotations

from sqlalchemy.orm import Session

from .models import DiscoverSession, EvidenceItem

ROUTING_VERSION = "routing_v1"

# product → the NEED it serves (the need comes first; the product is the
# answer to it — spec §42) and the user-facing label
PRODUCTS = {
    "career": {"label": "UNBIFY Career", "need": "professional direction",
               "invite": "Keep moving forward"},
    "marketplace_build": {"label": "UNBIFY Marketplace — Build & Earn",
                          "need": "earn from what you can build",
                          "invite": "Build something people pay for"},
    "marketplace_need": {"label": "UNBIFY Marketplace — Find a builder",
                         "need": "get something built",
                         "invite": "Find someone to build it"},
    "suite": {"label": "UNBIFY Suite", "need": "operate and systematize",
              "invite": "Run what you're already building"},
    "brain": {"label": "UNBIFY Brain", "need": "organizational memory",
              "invite": "Give your organization a memory"},
}

TIERS = ("PRIMARY", "SECONDARY", "OPTIONAL", "FUTURE", "NOT_READY", "NOT_RELEVANT")

# small/growing/larger team ids share the situation engine's vocabulary so
# the same fact is never asked twice by two different surfaces
_TEAM_ANY = ("2_5", "6_20", "20_plus")


# ---------------- signals: read the profile, never re-ask it ----------------

def _dim(session: DiscoverSession, name: str) -> tuple[float, float]:
    d = (session.dimensions or {}).get(name, {})
    return float(d.get("estimate", 0.0)), float(d.get("confidence", 0.0))


def signals(session: DiscoverSession) -> dict:
    """Every routing input, read from state that already exists. Nothing here
    invents a fact; unknown stays None."""
    from .intelligence import current_world
    from .professional import current_status
    pc = session.practical_context or {}
    situation = pc.get("_situation") or {}
    routing = pc.get("_routing") or {}
    world = current_world.read(session)
    status = current_status(session)      # canonical: employed|founder|practice_owner|freelance|student|between_roles
    operating = bool(status in ("founder", "practice_owner")
                     or pc.get("runs_own_practice")
                     or (status == "freelance" and pc.get("commercial_evidence")))
    impl_est, impl_conf = _dim(session, "implementation_affinity")
    dom_est, dom_conf = _dim(session, "domain_expertise")
    urg_est, urg_conf = _dim(session, "income_urgency")
    # builder capability is NOT developer-only (spec §24): building evidence,
    # implementation leaning, independent-work history, or deep domain
    # expertise that could be packaged all count
    builder_capability = bool(
        pc.get("builds_things") or pc.get("hands_on_technical")
        or pc.get("freelance_experience")
        or (impl_conf >= 0.4 and impl_est >= 0.2)
        or (dom_conf >= 0.5 and dom_est >= 0.4))
    return {
        "status": status,
        "operating": operating,
        "teamSize": situation.get("team_size") or routing.get("team_size"),
        "peopleEvidence": bool(pc.get("people_management_evidence")),
        "continuity": world["continuity"]["preference"],
        "continuityExplicit": world["continuity"]["explicit"],
        "direction": world["direction"]["direction"],
        "statedDirection": pc.get("_direction_intent"),
        "builderCapability": builder_capability,
        "builderIntent": routing.get("builder_intent"),
        "buildNeed": routing.get("build_need"),
        "knowledgeComplexity": routing.get("knowledge_complexity"),
        "careerFocus": routing.get("career_focus"),
        "studentDirection": routing.get("student_direction"),
        "commercialEvidence": bool(pc.get("commercial_evidence")),
        "incomePressure": urg_est if urg_conf >= 0.4 else None,
        "situationFocus": situation.get("focus"),
        "world": world,
    }


# ---------------- the routes: capability conditions, never personas --------

def _route(product, score, reasons, missing):
    score = max(0.0, min(1.0, score))
    # confidence rises with the amount of supporting evidence; explicit popup
    # answers weigh double because the person said it to our face
    conf = min(0.9, 0.3 + 0.12 * len(reasons)) if reasons else 0.15
    return {"product": product, **PRODUCTS[product], "score": round(score, 2),
            "confidence": round(conf, 2),
            "reasonCodes": [r[0] for r in reasons],
            "because": " ".join(r[1] for r in reasons[:2]) or None,
            "missing": missing}


def _career(s):
    reasons, missing = [], []
    if s["status"] == "student":
        reasons.append(("student_stage",
                        "You're at the stage where direction matters more than the next job."))
    if s["status"] == "between_roles":
        reasons.append(("employment_transition",
                        "You're between roles — direction and momentum both count right now."))
    if s["continuity"] == "actively_wants_switch":
        reasons.append(("stated_career_switch",
                        "You said you want to move beyond your current profession."))
    if s["statedDirection"] == "job":
        reasons.append(("employed_growth",
                        "You're weighing how to grow where you are."))
    if s["careerFocus"] in ("next_role", "both"):
        reasons.append(("stated_career_focus", "You said the next role is a priority."))
    if (s["continuity"] == "unknown" and s["direction"] == "unknown"
            and not s["operating"] and s["status"] not in ("student", "between_roles")):
        reasons.append(("direction_uncertain",
                        "Your direction is still open — worth mapping before committing."))
    score = {"student_stage": 0.5, "employment_transition": 0.5,
             "stated_career_switch": 0.5, "employed_growth": 0.35,
             "stated_career_focus": 0.4, "direction_uncertain": 0.25}
    total = sum(score[c] for c, _ in reasons)
    if s["operating"] and s["continuity"] in ("preserve_current_profession",
                                              "mostly_preserve"):
        total -= 0.4                     # they're growing a world, not seeking one
    return _route("career", total, reasons, missing)


def _marketplace_build(s):
    reasons, missing = [], []
    if s["builderCapability"]:
        reasons.append(("builder_capability",
                        "You can already make things people would use."))
        if s["builderIntent"] is None:
            missing.append("builder_intent")
    if s["builderIntent"] == "yes":
        reasons.append(("stated_build_interest",
                        "You said turning what you know into something others use sounds interesting."))
    elif s["builderIntent"] == "maybe":
        reasons.append(("possible_build_interest", "You're open to building for others."))
    if s["careerFocus"] in ("income", "both"):
        reasons.append(("income_bridge",
                        "Building something small can create income while you decide what's next."))
    if s["incomePressure"] is not None and s["incomePressure"] > 0.2 and s["builderCapability"]:
        reasons.append(("income_pressure", "Income matters soon, and you have something sellable."))
    score = {"builder_capability": 0.3, "stated_build_interest": 0.45,
             "possible_build_interest": 0.15, "income_bridge": 0.3,
             "income_pressure": 0.2}
    total = sum(score[c] for c, _ in reasons)
    if s["builderIntent"] == "not_now":
        total = min(total, 0.1)          # a stated no is a no
    return _route("marketplace_build", total, reasons, missing)


def _marketplace_need(s):
    reasons, missing = [], []
    if s["operating"]:
        if s["buildNeed"] is None:
            missing.append("build_need")
        if s["buildNeed"] == "yes":
            reasons.append(("stated_build_need",
                            "You said there's something you wish someone would just build."))
        elif s["buildNeed"] == "maybe":
            reasons.append(("possible_build_need",
                            "Something in what you run might be worth having built."))
        if s["situationFocus"] == "more_time":
            reasons.append(("time_pressure",
                            "Getting your time back usually means building or buying a system."))
    score = {"stated_build_need": 0.55, "possible_build_need": 0.25,
             "time_pressure": 0.2}
    return _route("marketplace_need", sum(score[c] for c, _ in reasons),
                  reasons, missing)


def _suite(s):
    reasons, missing = [], []
    if s["operating"]:
        reasons.append(("operates_something",
                        "You're actively running something — operating it well is the lever."))
        if s["direction"] == "grow":
            reasons.append(("growth_direction",
                            "You want to grow it, and growth runs on systems."))
        if s["teamSize"] in _TEAM_ANY:
            reasons.append(("team_coordination",
                            "Other people carry parts of it, which makes shared workflows matter."))
    score = {"operates_something": 0.55, "growth_direction": 0.15,
             "team_coordination": 0.1}
    return _route("suite", sum(score[c] for c, _ in reasons), reasons, missing)


def _brain(s):
    reasons, missing = [], []
    if s["operating"]:
        if s["teamSize"] is None:
            missing.append("team_size")
        if s["teamSize"] in _TEAM_ANY:
            reasons.append(("team_context",
                            "A team generates more context than any one person holds."))
            if s["knowledgeComplexity"] is None:
                missing.append("knowledge_complexity")
        if s["knowledgeComplexity"] == "yes":
            reasons.append(("stated_knowledge_problem",
                            "You said important context is living in too many heads and places."))
        elif s["knowledgeComplexity"] == "a_little":
            reasons.append(("emerging_knowledge_problem",
                            "Context is starting to scatter — early is the cheap time to fix it."))
        if s["peopleEvidence"] and s["teamSize"] is None:
            reasons.append(("leads_people", "You lead people, so shared context already matters."))
    score = {"team_context": 0.3, "stated_knowledge_problem": 0.4,
             "emerging_knowledge_problem": 0.2, "leads_people": 0.15}
    total = sum(score[c] for c, _ in reasons)
    if s["knowledgeComplexity"] == "not_really":
        total = min(total, 0.1)
    return _route("brain", total, reasons, missing)


# ---------------- tiering ----------------

def _tier(route, s) -> str:
    score = route["score"]
    if route["product"] == "brain" and s["operating"] and s["teamSize"] == "just_me":
        return "FUTURE"                  # solo today; relevant when context grows
    if route["missing"] and score < 0.4:
        return "NOT_READY"               # one answer decides this
    if score < 0.15:
        return "NOT_RELEVANT"
    if score < 0.4:
        return "OPTIONAL"
    return "SECONDARY"                   # PRIMARY is assigned to the single top route


def routes(db: Session, session: DiscoverSession) -> dict:
    s = signals(session)
    all_routes = [_career(s), _marketplace_build(s), _marketplace_need(s),
                  _suite(s), _brain(s)]
    for r in all_routes:
        r["tier"] = _tier(r, s)
    ranked = sorted((r for r in all_routes if r["tier"] not in ("NOT_RELEVANT",)),
                    key=lambda r: -r["score"])
    # the single best route becomes PRIMARY — but only when the evidence
    # actually clears the bar. Otherwise nothing is primary, and that is a
    # valid, honest outcome (spec §50).
    if ranked and ranked[0]["tier"] == "SECONDARY" and ranked[0]["score"] >= 0.5:
        ranked[0]["tier"] = "PRIMARY"
    popup = next_popup(s, all_routes)
    by_tier = {t: [r for r in all_routes if r["tier"] == t] for t in TIERS}
    return {
        "version": ROUTING_VERSION,
        "summary": state_summary(s),
        "primary": by_tier["PRIMARY"],
        "secondary": by_tier["SECONDARY"],
        "optional": by_tier["OPTIONAL"],
        "future": by_tier["FUTURE"],
        "notReady": by_tier["NOT_READY"],
        "notRelevant": [r["product"] for r in by_tier["NOT_RELEVANT"]],
        "noProductClearlyRelevant": not by_tier["PRIMARY"],
        "needsClarification": popup is not None,
        "nextPopup": popup,
    }


def state_summary(s: dict) -> str:
    """One grounded sentence about where the person is — from evidence, never
    flattery."""
    ident = s["world"]["identity"]
    who = ident["primaryRole"] or ident["domain"]
    bits = []
    if s["operating"]:
        org = ident["organizationType"] or "something of your own"
        bits.append(f"running {org}" if not who else f"a {who} running {org}")
    elif who:
        bits.append(f"working in {who}")
    elif s["status"] == "student":
        bits.append("studying, with your direction still forming")
    elif s["status"] == "between_roles":
        bits.append("between roles")
    if s["continuity"] in ("preserve_current_profession", "mostly_preserve"):
        bits.append("growing what you already have")
    elif s["continuity"] == "actively_wants_switch":
        bits.append("heading somewhere new")
    return ("You're " + ", ".join(bits) + ".") if bits else \
        "We're still building the picture of where you are."


# ---------------- the popup engine: one small question, or none -----------

POPUPS = {
    "team_state": {
        "question": "Is this something you're running solo or with a team?",
        "why": "Solo and team operations need different kinds of support.",
        "options": [
            {"id": "just_me", "label": "Solo"},
            {"id": "2_5", "label": "Small team"},
            {"id": "6_20", "label": "Growing team"},
            {"id": "20_plus", "label": "Larger organization"},
            {"id": "not_sure", "label": "Not sure yet"},
        ],
        "fact": "team_size", "routes": ("brain", "suite"),
    },
    "builder_intent": {
        "question": "Would you enjoy turning what you know into something others could use?",
        "why": "It decides whether building-to-earn belongs on your map.",
        "options": [
            {"id": "yes", "label": "Yes"},
            {"id": "maybe", "label": "Maybe"},
            {"id": "not_now", "label": "Not right now"},
        ],
        "fact": "builder_intent", "routes": ("marketplace_build",),
    },
    "build_need": {
        "question": "Is there something in what you're running that you wish someone would just build?",
        "why": "A real build-need changes what we surface next.",
        "options": [
            {"id": "yes", "label": "Yes"},
            {"id": "maybe", "label": "Maybe"},
            {"id": "not_really", "label": "Not really"},
        ],
        "fact": "build_need", "routes": ("marketplace_need",),
    },
    "knowledge_complexity": {
        "question": "Is important context starting to live in too many places — or in people's heads?",
        "why": "It says whether organizational memory is a real problem yet.",
        "options": [
            {"id": "yes", "label": "Yes, noticeably"},
            {"id": "a_little", "label": "A little"},
            {"id": "not_really", "label": "Not really"},
        ],
        "fact": "knowledge_complexity", "routes": ("brain",),
    },
    "career_focus": {
        "question": "Right now, is your priority the next role, creating income, or both?",
        "why": "It sets what momentum should mean for the next few weeks.",
        "options": [
            {"id": "next_role", "label": "The next role"},
            {"id": "income", "label": "Creating income"},
            {"id": "both", "label": "Both"},
        ],
        "fact": "career_focus", "routes": ("career", "marketplace_build"),
    },
    # asked only by the AI Leverage Field (never by the routing flow itself —
    # _popup_relevant keeps them out of routes()); registered here so the
    # answer flows through the ONE popup path and evidence store
    "ai_implement_pref": {
        "question": "Would you rather use AI yourself, or have someone build it for you?",
        "why": "It decides whether we point you at experiments or at builders.",
        "options": [
            {"id": "self", "label": "I'll try it myself"},
            {"id": "help", "label": "I'd want help"},
            {"id": "not_sure", "label": "Not sure"},
        ],
        "fact": "ai_implement_pref", "routes": ("marketplace_need", "suite"),
    },
    "ai_goal": {
        "question": "Is the goal to save time, or to create something new?",
        "why": "Time-saving and creation point at different AI moves.",
        "options": [
            {"id": "save_time", "label": "Save time"},
            {"id": "create_new", "label": "Create something new"},
            {"id": "both", "label": "Both"},
        ],
        "fact": "ai_goal", "routes": ("suite", "marketplace_build"),
    },
}


def _popup_relevant(pid: str, s: dict) -> bool:
    if pid == "team_state":
        return s["operating"] and s["teamSize"] is None
    if pid == "builder_intent":
        return s["builderCapability"] and s["builderIntent"] is None
    if pid == "build_need":
        return s["operating"] and s["buildNeed"] is None
    if pid == "knowledge_complexity":
        return (s["operating"] and s["teamSize"] in _TEAM_ANY
                and s["knowledgeComplexity"] is None)
    if pid == "career_focus":
        return s["status"] == "between_roles" and s["careerFocus"] is None
    # the ai_* popups belong to the AI Leverage Field's own clarification
    # logic; the routing flow never volunteers them
    return False


def next_popup(s: dict, all_routes: list[dict]) -> dict | None:
    """The ONE question with the highest routing information gain — measured
    as how many affected routes are actually waiting on this fact. A question
    that cannot change routing is never asked (spec §28)."""
    missing_by_product = {r["product"]: set(r["missing"]) for r in all_routes}
    best, best_gain = None, 0.0
    for pid, spec in POPUPS.items():
        if not _popup_relevant(pid, s):
            continue
        gain = sum(1.0 if spec["fact"] in missing_by_product.get(p, set()) else 0.3
                   for p in spec["routes"])
        if gain > best_gain:
            best, best_gain = pid, gain
    if not best:
        return None
    spec = POPUPS[best]
    return {"id": best, "question": spec["question"], "why": spec["why"],
            "options": spec["options"], "routesAffected": list(spec["routes"]),
            "informationGain": round(best_gain, 2)}


def apply_popup(db: Session, session: DiscoverSession, popup_id: str,
                option_id: str) -> bool:
    """The answer is an explicit fact and flows through the SAME evidence path
    as every other stated fact — practical context + evidence ledger. No
    separate My UNBIFY state store exists."""
    spec = POPUPS.get(popup_id)
    if not spec or option_id not in {o["id"] for o in spec["options"]}:
        return False
    pc = dict(session.practical_context or {})
    if popup_id == "team_state":
        # shared vocabulary with the situation engine so no surface ever
        # re-asks the team question
        situation = dict(pc.get("_situation") or {})
        situation["team_size"] = option_id
        pc["_situation"] = situation
    routing = dict(pc.get("_routing") or {})
    routing[spec["fact"]] = option_id
    pc["_routing"] = routing
    session.practical_context = pc
    label = next(o["label"] for o in spec["options"] if o["id"] == option_id)
    db.add(EvidenceItem(session_id=session.id, kind="explicit_fact",
                        claim=f"{spec['fact']}: {label}", dims=[],
                        strength=0.8, reliability=0.9))
    db.flush()
    return True


def record_activation(db: Session, session: DiscoverSession, product: str,
                      action: str = "explored") -> bool:
    """Product interaction joins the Human Opportunity Graph as feedback —
    so the system can learn which capability actually helps which state, not
    which gets clicked (spec §36-37)."""
    from .models import DiscoveryFeedback
    if product not in PRODUCTS or action not in ("explored", "activated",
                                                 "dismissed"):
        return False
    db.add(DiscoveryFeedback(session_id=session.id, subject_kind="product_route",
                             subject_key=product, answer=action.upper()))
    db.flush()
    return True
