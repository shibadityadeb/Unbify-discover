"""Professional Position Model — evidence-based understanding of the person's
professional reality, kept beside the Human State Model. Status-dependent
question routing lives here; the LLM only extracts structure from free text,
never infers psychology."""
from __future__ import annotations

from sqlalchemy.orm import Session

from .llm import gateway
from .models import DiscoverSession

STATUS_MAP = {
    "employed_good": "employed", "employed_stale": "employed",
    "founder": "founder", "freelance": "freelance",
    "student": "student", "between": "between_roles",
    # a professional who owns the practice they work in — doctor with a
    # clinic, lawyer with a firm, architect with a studio. NOT "founder":
    # the profession stays primary, ownership is the second role.
    "practice_owner": "practice_owner",
}


def get_position(session: DiscoverSession) -> dict:
    return dict((session.practical_context or {}).get("professional", {}))


def set_position(session: DiscoverSession, updates: dict) -> None:
    pc = dict(session.practical_context or {})
    prof = dict(pc.get("professional", {}))
    prof.update({k: v for k, v in updates.items() if v})
    pc["professional"] = prof
    session.practical_context = pc


def current_status(session: DiscoverSession) -> str | None:
    raw = (session.practical_context or {}).get("current_status")
    if raw:
        return STATUS_MAP.get(raw, raw)
    return None


def status_allows(session: DiscoverSession, requires: list[str] | None) -> bool:
    if not requires:
        return True
    status = current_status(session)
    if status is None:
        return False  # branch questions wait until status is known
    return status in requires


DOMAIN_KEYWORDS = {
    # a keyword REFERENCE, never the only method — the LLM path normalizes
    # professions this list has never heard of. "engineer" alone is not
    # software: a biomedical engineer at a hospital is health + engineering.
    "software": ["software", "coding", "developer", "programming", "apps", "web"],
    "logistics": ["logistics", "supply chain", "warehouse", "shipping"],
    "design": ["design", "designer", "brand", "visual"],
    "marketing": ["marketing", "growth", "ads", "content"],
    "finance": ["finance", "accounting", "investment", "banking", "investor",
                "venture capital", "fund"],
    "health": ["health", "medical", "clinic", "nurse", "doctor", "hospital",
               "patient", "physician", "surgeon", "dental", "therapist", "medicine"],
    "legal": ["law firm", "lawyer", "attorney", "legal", "advocate", "paralegal"],
    "education": ["teacher", "teaching", "education", "tutor", "school",
                  "professor", "lecturer"],
    "hospitality": ["restaurant", "cafe", "hotel", "chef", "catering", "bakery"],
    "architecture": ["architect", "architecture"],
    "research": ["research", "researcher", "scientist", "academic"],
    "agriculture": ["farm", "farming", "agriculture"],
    "operations": ["operations", "process", "ops"],
    "sales": ["sales", "selling", "business development"],
    "engineering": ["engineering", "engineer", "mechanical", "electrical", "civil"],
}


def _detect_domain(t: str) -> str | None:
    """Most-evidence-wins, never first-match-wins: the domain with the most
    matched keywords, ties broken by the longer (more specific) match."""
    best, best_key = (0, 0), None
    for domain, words in DOMAIN_KEYWORDS.items():
        hits = [w for w in words if w in t]
        score = (len(hits), max((len(w) for w in hits), default=0))
        if hits and score > best:
            best, best_key = score, domain
    return best_key


_PRACTICE_WORDS = ("clinic", "practice", "firm", "studio", "restaurant", "shop",
                   "store", "salon", "agency", "school", "farm", "workshop", "gym",
                   "pharmacy", "lab", "bakery", "hotel", "cafe", "garage",
                   "consultancy", "gallery", "surgery")


def heuristic_extract(text: str) -> dict:
    """Deterministic extraction so the engine adapts even with the LLM offline.
    One natural answer may close multiple uncertainties (status, domain,
    independent work, experience)."""
    import re as _re
    t = text.lower()
    facts: dict = {}
    if any(w in t for w in ("student", "studying", "university", "college", "final year", "undergrad")):
        facts["current_status"] = "student"
    if any(w in t for w in ("freelanc", "clients of my own", "my own clients", "side project", "side business")):
        facts["freelance_experience"] = True
    m = _re.search(r"\bi (?:run|own|operate|manage) (?:my|a|an|our)?\s*(?:own\s+)?(" +
                   "|".join(_PRACTICE_WORDS) + r")\b", t)
    if m:
        facts["runs_own_practice"] = True
        facts["practice_kind"] = m.group(1)
        facts["current_status"] = facts.get("current_status") or "practice_owner"
    if any(w in t for w in ("founder", "my company", "my startup", "my business", "co-founder")):
        facts["current_status"] = facts.get("current_status") or "founder"
    if any(w in t for w in ("my team", "team of", "direct reports", "manage a team",
                            "manage people", "i lead a team")):
        facts["management_exposure"] = True
    # bare "I manage <software things>" is ambiguous — never a management fact
    domain = _detect_domain(t)
    if domain:
        facts["domain"] = domain
    import re
    m = re.search(r"(\d+)\s*(?:\+\s*)?years?", t)
    if m:
        facts["years_mentioned"] = min(50, int(m.group(1)))
    if any(w in t for w in ("built", "building", "shipped", "launched", "created")):
        facts["builds_things"] = True
    if any(w in t for w in ("paid", "customers", "revenue", "sold", "earning", "local businesses")):
        facts["commercial_evidence"] = True
    return facts


def apply_extracted_facts(session: DiscoverSession, facts: dict) -> list[str]:
    """Explicit facts immediately reshape eligibility. Returns fact keys set."""
    if not facts:
        return []
    pc = dict(session.practical_context or {})
    changed = []
    if facts.get("current_status") and not pc.get("current_status"):
        pc["current_status"] = facts["current_status"]
        changed.append("current_status")
    for key in ("freelance_experience", "management_exposure", "builds_things",
                "commercial_evidence", "years_mentioned", "runs_own_practice",
                "practice_kind", "career_continuity"):
        if key in facts and key not in pc:
            pc[key] = facts[key]
            changed.append(key)
    session.practical_context = pc
    if facts.get("domain") or facts.get("industry"):
        set_position(session, {"domain": facts.get("domain"), "industry": facts.get("industry")})
        changed.append("domain")
    return changed


def extract_profession(db: Session, session: DiscoverSession, text: str) -> list[str]:
    """Structured extraction: LLM when available, deterministic heuristics always.
    The raw answer persists separately; extraction is contextual data, never
    authoritative psychology. Returns the list of fact keys that changed."""
    facts = heuristic_extract(text)
    out = gateway.generate(db, "professional_extraction_v1", {"text": text[:300]})
    if out and isinstance(out, dict):
        set_position(session, {
            "domain": str(out.get("domain", ""))[:60] or None,
            "industry": str(out.get("industry", ""))[:60] or None,
            "function": str(out.get("function", ""))[:60] or None,
            "activities": [str(a)[:50] for a in (out.get("activities") or [])[:5]] or None,
        })
    return apply_extracted_facts(session, facts)
