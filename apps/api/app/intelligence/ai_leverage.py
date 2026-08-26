"""AI LEVERAGE FIELD — "What AI unlocks for you": given what this person
already knows and does, what could they do differently with AI?

Not a career recommender, not a tools directory, not one score. The field is
a structured possibility space built from state the system already holds —
the capability profile (tasks_performed, human_essential), the Current World
(identity, continuity, direction), the Opportunity Profile (intent,
readiness, leverage) and the My UNBIFY routing signals. No profession is
hardcoded anywhere: tasks come from what the person said they do, and the
classifier below recognizes WORK SHAPES (repetitive, decision, research…),
which are universal.

Structure:
  tasks      — the person's activities, classified into work-shape categories
  moves      — AILeverageMove: task × transformation shape, with explicit
               human/AI roles, an internal scorecard, an implementation mode
               (solo / assisted / team / builder / product), an optional
               product route (need-first, never an ad) and a small,
               reversible, measurable first experiment
  tiers      — NOW (try it yourself), NEXT (worth building), BEYOND (what it
               could grow into), gated by continuity: an explicit wish to
               preserve the profession keeps every BEYOND move anchored in it
  guardrail  — decision/judgment/relationship work is never AUTOMATE: the AI
               role is preparation, the human role is the call. The LLM can
               phrase a move; it can never invent one, score one, or claim AI
               replaces professional judgment (replacement claims are
               rejected at the boundary).

Feedback ("not for me", "already doing this"…) is evidence: it enters the
ledger through the standard feedback endpoint and reshapes prominence on the
next compute. Cached in DiscoveryCache kind="ai_leverage"; the cache key
covers the capability profile, the answered facts and the feedback state, so
a new answer is never silently ignored."""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime

from sqlalchemy.orm import Session

from ..llm import gateway
from ..models import DiscoverSession, DiscoveryCache, DiscoveryFeedback

FIELD_VERSION = "ai_leverage_field_v1"

# ---------------- task categories: work shapes, not professions ----------

_CATEGORY_LEXICON = {
    # structured, recurring work with a repeatable shape
    "repetitive": ("paperwork", "data entry", "entry", "filing", "scheduling",
                   "invoicing", "billing", "admin", "administration", "forms",
                   "logging", "bookkeeping", "reporting", "records",
                   "follow-up", "followup", "follow up", "intake", "rostering"),
    # producing and maintaining written knowledge
    "knowledge": ("documentation", "documenting", "notes", "writing", "specs",
                  "reports", "summaries", "drafting", "memos", "charting",
                  "curriculum", "grant", "proposals", "briefs", "minutes"),
    # judgment calls with consequences
    "decision": ("diagnosis", "assessment", "judgment", "decision", "decisions",
                 "review", "evaluation", "diligence", "triage", "prescribing",
                 "grading", "sentencing", "underwriting", "approval", "strategy",
                 "planning", "prioritization", "case analysis", "analysis"),
    # exchanging words with people
    "communication": ("communication", "emails", "email", "messaging",
                      "outreach", "correspondence", "updates", "presenting",
                      "presentations", "negotiation", "pitching", "feedback"),
    # finding and absorbing information
    "research": ("research", "literature", "sourcing", "search", "reading",
                 "discovery", "investigation", "benchmarking", "scouting",
                 "monitoring", "review of literature"),
    # making new things
    "creative": ("design", "creating", "content", "creation", "authoring",
                 "composing", "storytelling", "branding", "visuals",
                 "lesson planning", "prototyping", "ideation"),
    # keeping an operation running
    "operational": ("operations", "coordination", "logistics", "management",
                    "workflow", "delivery", "dispatch", "inventory",
                    "practice management", "maintenance", "compliance",
                    "supervision", "onboarding"),
    # working directly with the people served
    "interaction": ("patient", "client", "customer", "student", "stakeholder",
                    "consultation", "consulting", "teaching", "tutoring",
                    "counseling", "coaching", "mentoring", "interviewing",
                    "care", "support", "advising"),
}

# categories where the human is primary and automation is off the table —
# the high-stakes guardrail is structural, not a profession list
_JUDGMENT_CATEGORIES = {"decision", "interaction"}


def _classify(activity: str) -> str:
    t = " " + activity.lower().strip() + " "
    best, best_score = "general", 0
    for cat, words in _CATEGORY_LEXICON.items():
        score = sum(len(w) for w in words if w in t)
        if score > best_score:
            best, best_score = cat, score
    return best


# ---------------- transformation shapes per category (spec §6-§7) --------

# category → [(shape, ai_role, human_role, complexity)]
# complexity: how hard the move is to stand up (drives implementation mode)
_CATEGORY_MOVES: dict[str, list[tuple[str, str, str, str]]] = {
    "repetitive": [
        ("AUTOMATE", "performs the structured, repeatable part",
         "reviews the output and handles exceptions", "low"),
        ("SCALE", "absorbs volume so more gets handled without more hours",
         "keeps ownership of quality", "medium"),
    ],
    "knowledge": [
        ("AUGMENT", "produces a first draft from your own material",
         "reviews, corrects, and owns the final version", "low"),
        ("ACCELERATE", "compresses the assembly work around each document",
         "spends the recovered time on the substance", "low"),
    ],
    "decision": [
        ("AUGMENT", "prepares the evidence, options and counter-arguments",
         "makes the call — the judgment stays yours", "low"),
        ("DISCOVER", "surfaces patterns across your past cases you could not "
                     "practically see before",
         "decides what the patterns mean", "medium"),
    ],
    "communication": [
        ("PERSONALIZE", "tailors each message from context you already hold",
         "sets the intent and signs off", "low"),
        ("SCALE", "keeps more threads warm than one person can",
         "owns the relationships", "medium"),
    ],
    "research": [
        ("ACCELERATE", "reads wide and returns the relevant slice with sources",
         "verifies and interprets what matters", "low"),
        ("DISCOVER", "cross-references sources you would not have time to",
         "judges credibility and relevance", "medium"),
    ],
    "creative": [
        ("CREATE", "multiplies the variations you can explore",
         "keeps the taste and the final cut", "low"),
        ("AUGMENT", "handles production mechanics around the idea",
         "owns the idea itself", "low"),
    ],
    "operational": [
        ("AUTOMATE", "runs the routine steps of the workflow",
         "designs the workflow and handles the exceptions", "medium"),
        ("IMPROVE", "watches the operation and flags drift early",
         "decides what to change", "medium"),
    ],
    "interaction": [
        ("AUGMENT", "prepares context before, and captures follow-ups after",
         "leads the relationship — this work stays human", "low"),
    ],
    "general": [
        ("AUGMENT", "assists the parts with repeatable structure",
         "keeps direction and judgment", "low"),
    ],
}

_SHAPE_LABEL = {
    "AUTOMATE": "automate", "AUGMENT": "augment", "ACCELERATE": "accelerate",
    "IMPROVE": "improve", "SCALE": "scale", "PERSONALIZE": "personalize",
    "DISCOVER": "discover", "CREATE": "create", "MONETIZE": "monetize",
    "BUILD": "build", "OPERATE": "systemize", "LEARN": "learn",
}

_SHAPE_CHANGE = {
    "AUTOMATE": "the repetitive part of {activity} stops costing you hours",
    "AUGMENT": "{activity} starts from a strong draft instead of a blank page",
    "ACCELERATE": "{activity} takes a fraction of the time it does today",
    "IMPROVE": "{activity} becomes more consistent without more effort",
    "SCALE": "you handle more {activity} without proportionally more hours",
    "PERSONALIZE": "{activity} becomes individual for each person you serve",
    "DISCOVER": "{activity} reveals patterns you could not practically see",
    "CREATE": "{activity} produces output that was not practical before",
    "MONETIZE": "what you know becomes something people can pay for directly",
    "BUILD": "a real product or service grows out of your expertise",
    "OPERATE": "the recurring work becomes a system that runs without you",
    "LEARN": "you build the next capability in a fraction of the usual time",
}

# small, reversible, measurable (spec §30)
_SHAPE_EXPERIMENT = {
    "AUTOMATE": ("Pick one real instance of {activity} this week, let AI do the "
                 "structured part, and count the minutes saved and the "
                 "corrections needed."),
    "AUGMENT": ("For one week, start each piece of {activity} from an AI first "
                "draft — the final judgment stays yours; note where the draft "
                "helped and where it misled."),
    "ACCELERATE": ("Time one typical round of {activity} as you do it now, then "
                   "once with AI assistance, and compare honestly."),
    "IMPROVE": ("Run one week of {activity} with an AI second-check and count "
                "what it caught that you would have shipped."),
    "SCALE": ("Take one unit of {activity} you would normally decline for lack "
              "of time and handle it with AI carrying the routine part."),
    "PERSONALIZE": ("Pick five people you serve and send each a genuinely "
                    "individual version of what is normally one-size — "
                    "measure the response."),
    "DISCOVER": ("Feed one month of your own past {activity} into an analysis "
                 "pass and write down the one pattern you did not expect."),
    "CREATE": ("Produce one small piece you have wanted to make but never had "
               "production time for, in a single evening."),
    "MONETIZE": ("Price the smallest sellable version of this and offer it to "
                 "one person who already trusts your work."),
    "BUILD": ("Write the one-page description of the tool you wish existed in "
              "your work, and sketch its first screen or step."),
    "OPERATE": ("Map one recurring workflow end to end and mark every step "
                "that does not actually need you."),
    "LEARN": ("Spend three evenings this week learning the one capability that "
              "keeps appearing in your gaps, with AI as the tutor."),
}

_EXPECTED_VALUE = {
    "AUTOMATE": 0.65, "AUGMENT": 0.6, "ACCELERATE": 0.55, "IMPROVE": 0.5,
    "SCALE": 0.6, "PERSONALIZE": 0.55, "DISCOVER": 0.6, "CREATE": 0.55,
    "MONETIZE": 0.7, "BUILD": 0.7, "OPERATE": 0.65, "LEARN": 0.6,
}

# LLM boundary (spec §21 / test 8): narrative that claims replacement of the
# human is rejected wholesale — structured intelligence never allows it
_REPLACEMENT_CLAIM = re.compile(
    r"\breplac\w*\b|\binstead of you\b|\bwithout you\b|\bno longer need"
    r"|\btakes? over\b|\bhands? off the (decision|judgment)", re.I)


def _sanitize(text: str | None, human_primary: bool) -> str | None:
    if not text or not isinstance(text, str):
        return None
    text = text.strip()[:220]
    # replacement language never survives the boundary, primary or not — the
    # deterministic phrasing is always there to fall back to
    if _REPLACEMENT_CLAIM.search(text):
        return None
    return text or None


# ---------------- tasks from the person's own evidence -------------------

def _tasks(session: DiscoverSession, profile: dict) -> list[dict]:
    pc = session.practical_context or {}
    seen, out = set(), []
    stated = [str(a) for a in ((pc.get("professional") or {}).get("activities") or [])]
    for source, items, conf in (
            ("stated_activity", stated, 0.75),
            ("profile_task", [str(t) for t in (profile.get("tasks_performed") or [])], 0.6)):
        for raw in items:
            name = raw.strip().lower()[:60]
            if not name or name in seen:
                continue
            seen.add(name)
            out.append({"activity": name, "category": _classify(name),
                        "source": source, "confidence": conf})
    return out[:10]


def _human_essential_overlap(task: dict, profile: dict) -> bool:
    """A task the extractor marked human-essential keeps the human primary
    whatever its lexical category says."""
    tokens = set(re.findall(r"[a-z]{3,}", task["activity"]))
    for item in profile.get("human_essential") or []:
        if tokens & set(re.findall(r"[a-z]{3,}", str(item).lower())):
            return True
    return False


# ---------------- implementation mode (spec §9/§31) ----------------------

_TEAM_ANY = ("2_5", "6_20", "20_plus")

MODES = ("SOLO", "ASSISTED", "TEAM", "BUILDER_REQUIRED", "PRODUCT_REQUIRED",
         "UNKNOWN")

_MODE_LABEL = {
    "SOLO": "You could start this yourself.",
    "ASSISTED": "Worth starting with a little help.",
    "TEAM": "This is a team move.",
    "BUILDER_REQUIRED": "This probably needs someone to build it.",
    "PRODUCT_REQUIRED": "This needs real infrastructure under it.",
    "UNKNOWN": "How you'd implement this is still open.",
}


def _technical_capability(session: DiscoverSession) -> bool | None:
    """True / False when we have real evidence either way; None = unknown.
    Capability evidence, never profession (spec §9)."""
    pc = session.practical_context or {}
    if pc.get("builds_things") or pc.get("hands_on_technical") \
            or pc.get("works_with_software"):
        return True
    d = (session.dimensions or {}).get("implementation_affinity", {})
    if float(d.get("confidence", 0)) >= 0.5:
        return float(d.get("estimate", 0)) >= 0.15
    return None


def _implementation_mode(complexity: str, session: DiscoverSession,
                         sig: dict) -> str:
    pc = session.practical_context or {}
    pref = (pc.get("_routing") or {}).get("ai_implement_pref")
    tech = _technical_capability(session)
    team = sig.get("teamSize") in _TEAM_ANY
    if complexity == "low":
        return "ASSISTED" if pref == "help" else "SOLO"
    if complexity == "medium":
        if pref == "help":
            return "ASSISTED"
        if tech is True:
            return "SOLO"
        if team:
            return "TEAM"
        if tech is None and pref is None:
            return "UNKNOWN"
        return "ASSISTED"
    # high: real software / integration / deployment work
    if tech is True and (sig.get("builderIntent") in ("yes", "maybe")
                         or pc.get("builds_things")):
        return "SOLO"
    if team:
        return "TEAM"
    return "BUILDER_REQUIRED"


# ---------------- product routes: need first, never an ad (spec §33) -----

_ROUTE_INVITES = {
    "career": ("This capability is itself worth developing.",
               "Grow it with Career"),
    "marketplace_build": ("You could turn this into something others pay for.",
                          "Build & earn on Marketplace"),
    "marketplace_need": ("This probably needs a custom builder.",
                         "Find a builder on Marketplace"),
    "suite": ("This is worth systemizing.", "Build it with Suite"),
    "brain": ("Your work is accumulating knowledge worth preserving and "
              "acting on.", "Give it a memory with Brain"),
}


def _product_route(shape: str, mode: str, category: str, sig: dict) -> str | None:
    if shape == "LEARN":
        return "career"
    if shape in ("MONETIZE", "BUILD") and mode in ("SOLO", "TEAM") \
            and sig.get("builderCapability"):
        return "marketplace_build"
    if mode == "BUILDER_REQUIRED":
        return "marketplace_need"
    if mode == "PRODUCT_REQUIRED" or shape == "OPERATE" \
            or (shape == "SCALE" and sig.get("operating")):
        return "suite"
    if shape == "DISCOVER" and sig.get("teamSize") in _TEAM_ANY \
            and sig.get("knowledgeComplexity") in ("yes", "a_little"):
        return "brain"
    return None


def _route_payload(product: str | None) -> dict | None:
    if not product:
        return None
    need, invite = _ROUTE_INVITES[product]
    return {"product": product, "need": need, "invite": invite}


# ---------------- move construction --------------------------------------

def _move(task: dict, shape: str, ai_role: str, human_role: str,
          complexity: str, judgment: bool, session: DiscoverSession,
          sig: dict) -> dict:
    mode = _implementation_mode(complexity, session, sig)
    if judgment and shape == "AUTOMATE":      # structural guardrail (§21)
        shape, ai_role = "AUGMENT", "assists the structured part only"
    activity = task["activity"]
    scorecard = {
        "automation_potential": 0.1 if judgment else
            (0.75 if shape == "AUTOMATE" else 0.35),
        "augmentation_potential": 0.85 if judgment else 0.6,
        "human_judgment_requirement": 0.9 if judgment else 0.4,
        "implementation_complexity": {"low": 0.25, "medium": 0.55,
                                      "high": 0.85}[complexity],
        "expected_value": round(_EXPECTED_VALUE[shape] * task["confidence"], 2),
        "risk": 0.2 if judgment else 0.15,
    }
    route = _product_route(shape, mode, task["category"], sig)
    return {
        "key": f"{shape.lower()}:{activity}"[:80],
        "activity": activity,
        "category": task["category"],
        "shape": shape,
        "shapeLabel": _SHAPE_LABEL[shape],
        "expectedChange": _SHAPE_CHANGE[shape].format(activity=activity),
        "aiRole": ai_role,
        "humanRole": human_role,
        "humanPrimary": judgment,
        "mode": mode,
        "modeLabel": _MODE_LABEL[mode],
        "complexity": complexity,
        "confidence": round(task["confidence"], 2),
        "route": _route_payload(route),
        "firstExperiment": _SHAPE_EXPERIMENT[shape].format(activity=activity),
        "evidence": [f"{task['source'].replace('_', ' ')}: {activity}"],
        "_scorecard": scorecard,
    }


def _person_move(shape: str, activity: str, ai_role: str, human_role: str,
                 complexity: str, session: DiscoverSession, sig: dict,
                 evidence: list[str], confidence: float = 0.6) -> dict:
    task = {"activity": activity, "category": "general",
            "source": "profile", "confidence": confidence}
    m = _move(task, shape, ai_role, human_role, complexity, False, session, sig)
    m["evidence"] = evidence
    return m


def _task_moves(tasks: list[dict], profile: dict, session: DiscoverSession,
                sig: dict) -> list[dict]:
    moves = []
    for task in tasks:
        judgment = (task["category"] in _JUDGMENT_CATEGORIES
                    or _human_essential_overlap(task, profile))
        specs = _CATEGORY_MOVES.get(task["category"], _CATEGORY_MOVES["general"])
        for shape, ai_role, human_role, complexity in specs[:2]:
            moves.append(_move(task, shape, ai_role, human_role, complexity,
                               judgment, session, sig))
    return moves


def _situation(session: DiscoverSession, sig: dict) -> str:
    """Which mode the field operates in (spec §12-§16) — from status and
    facts, never from profession."""
    status = sig.get("status")
    if sig.get("operating"):
        return "operator"
    if status == "student":
        return "student"
    if status == "between_roles":
        return "transition"
    if status == "employed":
        return "employed"
    return "open"


_PRESERVING = ("preserve_current_profession", "mostly_preserve")


def _person_moves(session: DiscoverSession, sig: dict, world: dict,
                  situation: str) -> list[dict]:
    """Person-level moves beyond individual tasks — gated by situation,
    continuity and measured capability, never generated for everyone."""
    out = []
    preserving = (world["continuity"]["explicit"]
                  and world["continuity"]["preference"] in _PRESERVING)
    domain = world["identity"]["primaryRole"] or world["identity"]["domain"]
    anchor = f"what you already practice" if not domain else f"your {domain} work"

    if situation == "operator":
        out.append(_person_move(
            "OPERATE", "the recurring workflows you run",
            "carries the routine steps of the operation",
            "designs the system and handles what is genuinely yours",
            "medium", session, sig,
            ["stated: you operate something of your own"]))
        if sig.get("buildNeed") == "yes":
            out.append(_person_move(
                "BUILD", "the tool you wish someone would build",
                "makes a custom build far cheaper than it used to be",
                "defines what it must do", "high", session, sig,
                ["stated: there is something you wish someone would build"]))
    if situation in ("employed", "open"):
        out.append(_person_move(
            "LEARN", "the capability adjacent to your strongest work",
            "compresses the learning curve", "chooses what is worth learning",
            "low", session, sig,
            ["direction: growing where you are"], confidence=0.55))
    if situation == "student":
        out.append(_person_move(
            "LEARN", "the field you are studying",
            "acts as tutor, critic and practice partner",
            "does the actual learning", "low", session, sig,
            ["stated: you are studying"]))
        if sig.get("builderCapability"):
            out.append(_person_move(
                "BUILD", "a small real project from your coursework",
                "carries the production work a portfolio piece needs",
                "owns the idea and the finish", "medium", session, sig,
                ["evidence: you already build things"]))
    if situation == "transition":
        out.append(_person_move(
            "LEARN", "the capability the market keeps asking for near yours",
            "compresses the learning curve", "chooses the direction",
            "low", session, sig, ["status: between roles"]))
    # monetize: only with real builder capability or commercial evidence, and
    # always anchored to the current world when continuity says preserve
    if sig.get("builderCapability") and situation != "student" \
            and sig.get("builderIntent") != "not_now":
        out.append(_person_move(
            "MONETIZE", anchor,
            "handles packaging, drafting and delivery mechanics",
            "provides the expertise people would pay for", "medium",
            session, sig,
            ["evidence: capability others would pay for"]))
    return out


# ---------------- tiers: NOW / NEXT / BEYOND (spec §18) ------------------

def _tier(move: dict) -> str:
    if move["shape"] in ("MONETIZE", "BUILD"):
        return "beyond"
    if move["mode"] in ("SOLO", "ASSISTED") and move["complexity"] == "low":
        return "now"
    return "next"


# ---------------- feedback shapes prominence (spec §29) ------------------

def _feedback_state(db: Session, session: DiscoverSession) -> dict[str, str]:
    rows = (db.query(DiscoveryFeedback)
            .filter_by(session_id=session.id, subject_kind="ai_leverage")
            .order_by(DiscoveryFeedback.created_at.asc()).all())
    return {r.subject_key: r.answer for r in rows}


def _apply_feedback(moves: list[dict], fb: dict[str, str]) -> list[dict]:
    def prominence(m):
        answer = fb.get(m["key"])
        base = m["_scorecard"]["expected_value"]
        if answer == "NOT_FOR_ME":
            return base * 0.2
        if answer == "ALREADY_DOING":
            return base * 0.5
        if answer in ("WANT_THIS", "INTERESTING"):
            return base * 1.3
        return base
    for m in moves:
        answer = fb.get(m["key"])
        m["feedback"] = answer
        m["alreadyDoing"] = answer == "ALREADY_DOING"
        m["_prominence"] = prominence(m)
    return sorted(moves, key=lambda m: -m["_prominence"])


# ---------------- popups: one small question, or none (spec §27) ---------

AI_POPUPS = ("ai_implement_pref", "ai_goal")


def _needs_clarification(session: DiscoverSession, moves: list[dict]) -> dict | None:
    """Ask only when the answer would genuinely change the field. Uses the
    My UNBIFY popup definitions and answer path — one store, one vocabulary."""
    from .. import my_unbify
    pc = session.practical_context or {}
    routing = pc.get("_routing") or {}
    if any(m["mode"] == "UNKNOWN" for m in moves) \
            and routing.get("ai_implement_pref") is None \
            and _technical_capability(session) is None:
        spec = my_unbify.POPUPS["ai_implement_pref"]
        return {"id": "ai_implement_pref", "question": spec["question"],
                "why": spec["why"], "options": spec["options"]}
    if routing.get("ai_goal") is None \
            and not pc.get("_direction_intent") \
            and len(moves) >= 4:
        spec = my_unbify.POPUPS["ai_goal"]
        return {"id": "ai_goal", "question": spec["question"],
                "why": spec["why"], "options": spec["options"]}
    return None


# ---------------- LLM synthesis: language, never claims ------------------

def _synthesize(db: Session, moves: list[dict], world: dict) -> dict:
    """The model may re-phrase expectedChange and write one summary line.
    Structure, scores, modes and routes are already decided; any output that
    claims replacement of a human-primary move is discarded (test 8)."""
    if not moves:
        return {}
    out = gateway.generate(db, "ai_leverage_naming_v1", {
        "identity": {k: world["identity"][k] for k in
                     ("primaryRole", "domain", "organizationType")},
        "moves": [{"key": m["key"], "activity": m["activity"],
                   "shape": m["shapeLabel"], "aiRole": m["aiRole"],
                   "humanRole": m["humanRole"],
                   "humanPrimary": m["humanPrimary"]} for m in moves[:6]],
    })
    if not out or not isinstance(out, dict):
        return {}
    phrasings = {}
    for item in out.get("moves") or []:
        if not isinstance(item, dict):
            continue
        key = str(item.get("key") or "")
        move = next((m for m in moves if m["key"] == key), None)
        if not move:
            continue
        text = _sanitize(item.get("expectedChange"), move["humanPrimary"])
        if text:
            phrasings[key] = text
    summary = _sanitize(out.get("summary"), True)
    return {"summary": summary, "phrasings": phrasings}


# ---------------- the field ----------------------------------------------

def _fingerprint(session: DiscoverSession, profile_hash: str,
                 fb: dict[str, str]) -> str:
    pc = session.practical_context or {}
    routing = pc.get("_routing") or {}
    basis = {"profile": profile_hash, "version": FIELD_VERSION,
             "routing": {k: routing.get(k) for k in
                         ("ai_implement_pref", "ai_goal", "builder_intent",
                          "build_need", "knowledge_complexity")},
             "team": (pc.get("_situation") or {}).get("team_size"),
             "feedback": sorted(fb.items())}
    return hashlib.sha256(
        json.dumps(basis, sort_keys=True, default=str).encode()).hexdigest()[:32]


def field(db: Session, session: DiscoverSession, force: bool = False) -> dict:
    from .. import my_unbify
    from . import current_world, profile as profile_svc

    extracted = profile_svc.extract(db, session)
    profile = extracted["profile"]
    sig = my_unbify.signals(session)
    world = sig["world"]
    fb = _feedback_state(db, session)
    h = _fingerprint(session, extracted["profileHash"], fb)
    if not force:
        cached = (db.query(DiscoveryCache)
                  .filter_by(session_id=session.id, kind="ai_leverage",
                             profile_hash=h)
                  .order_by(DiscoveryCache.created_at.desc()).first())
        if cached:
            return cached.payload

    situation = _situation(session, sig)
    tasks = _tasks(session, profile)
    moves = _task_moves(tasks, profile, session, sig)
    moves += _person_moves(session, sig, world, situation)
    moves = _apply_feedback(moves, fb)

    synthesis = _synthesize(db, moves, world)
    for m in moves:
        better = (synthesis.get("phrasings") or {}).get(m["key"])
        if better:
            m["expectedChange"] = better

    tiers: dict[str, list] = {"now": [], "next": [], "beyond": []}
    for m in moves:
        tiers[_tier(m)].append(m)
    for t in tiers:
        tiers[t] = tiers[t][:4]

    top = next((m for tier in ("now", "next", "beyond") for m in tiers[tier]
                if not m.get("feedback")), None) or (moves[0] if moves else None)
    mode_counts: dict[str, int] = {}
    route_counts: dict[str, int] = {}
    shown = [m for tier in tiers.values() for m in tier]
    for m in shown:
        mode_counts[m["mode"]] = mode_counts.get(m["mode"], 0) + 1
        if m["route"]:
            route_counts[m["route"]["product"]] = \
                route_counts.get(m["route"]["product"], 0) + 1

    def _clean(m: dict) -> dict:
        out = {k: v for k, v in m.items()
               if not k.startswith("_")}          # internals stay internal
        return out

    payload = {
        "version": FIELD_VERSION,
        "situation": situation,
        "summary": {
            "line": synthesis.get("summary")
                or ("We looked at what you actually do, what you're trying to "
                    "achieve, and where your leverage lies — here is what AI "
                    "makes newly possible for you."),
            "strongest": ({
                "existingWork": top["activity"],
                "aiLeverage": f"AI {top['aiRole']}",
                "newPossibility": top["expectedChange"],
            } if top else None),
            "guardrail": "Where the judgment is yours, AI prepares — you decide.",
        },
        "now": [_clean(m) for m in tiers["now"]],
        "next": [_clean(m) for m in tiers["next"]],
        "beyond": [_clean(m) for m in tiers["beyond"]],
        "implementationModes": mode_counts,
        "productRoutes": [
            {**_route_payload(p), "count": n}
            for p, n in sorted(route_counts.items(), key=lambda kv: -kv[1])],
        "needsClarification": _needs_clarification(session, shown),
        "provenance": {
            "basis": extracted["basis"],
            "tasksFrom": sorted({t["source"] for t in tasks}) or ["profile"],
            "taskCount": len(tasks),
            "continuity": world["continuity"]["preference"],
            "computedAt": datetime.utcnow().isoformat() + "Z",
        },
    }
    db.add(DiscoveryCache(session_id=session.id, kind="ai_leverage",
                          profile_hash=h, payload=payload))
    db.flush()
    return payload
