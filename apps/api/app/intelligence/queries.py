"""QueryGenerator: capability profile + candidates + location → market search
queries. Queries are COMPOSED from the profile's own values — occupation,
domain, candidate search terms, skills, location variants — never copied from
a stored query list. Market evidence must be relevant to the person's CURRENT
WORLD (spec §44-45): a doctor's sweep asks about healthcare, not generic AI
trends; AI-suffixed variants run only when the profile itself supports them
or the person is open to changing worlds."""
from __future__ import annotations

MAX_QUERIES = 10


def generate(profile: dict, candidates: list[dict], geography: str | None = None,
             world: dict | None = None) -> dict:
    occupation = (profile.get("current_occupation") or "").strip().lower()
    industries = [str(x).lower() for x in profile.get("industry") or []]
    skills = [str(x).lower() for x in
              (profile.get("technical_skills") or []) + (profile.get("domain_knowledge") or [])]
    caps = [c.get("name", "") for c in profile.get("capabilities") or []]
    goals = [str(x).lower() for x in profile.get("career_goals") or []]
    intent = profile.get("entrepreneurial_intent", "none")
    continuity = ((world or {}).get("continuity") or {}).get("preference", "unknown")
    preserving = continuity in ("preserve_current_profession", "mostly_preserve")
    tech_relevant = bool(profile.get("technical_skills")
                         or profile.get("ai_experience")) or not preserving

    queries: list[str] = []

    def add(q: str):
        q = " ".join(q.split()).strip()
        if q and len(q) > 2 and q not in queries:
            queries.append(q)

    if occupation:
        add(occupation)                       # 1. current occupation demand
    if preserving and occupation:
        # growing the current world: the field's own demand picture first
        for ind in industries[:2]:
            add(ind)
        base = industries[0] if industries else occupation
        add(f"{base} manager")                # growth = capacity, team, operations
        add(f"senior {occupation}")
    for c in candidates:
        for t in c.get("searchTerms", [])[:2]:
            add(t)                            # 3/5. adjacent + AI-native roles, early —
                                              # these are what the sweep must cover
    if occupation and tech_relevant:
        add(f"{occupation} AI")               # 4. AI-enabled version of current work
    for ind in industries[:2]:
        if tech_relevant:
            add(f"{ind} AI")
            add(f"{ind} automation")
        else:
            add(ind)
    for s in (skills or caps)[:3]:
        if tech_relevant:
            add(f"{s} AI")                    # 2/7. transferable + emerging skills
        else:
            add(s)
    if intent in ("active", "operating"):
        base = industries[0] if industries else occupation
        if base:
            add(f"{base} consultant")         # 6. business/consulting demand
    for g in goals[:1]:
        add(g)
    return {"queries": queries[:MAX_QUERIES],
            "geography": (geography or profile.get("location") or "").strip() or None}
