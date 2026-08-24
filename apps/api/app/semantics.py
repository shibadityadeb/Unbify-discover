"""Per-construct semantic representation (Human Representation V2).

Each construct already carries versioned semantic anchors — the plain-language
positive/negative phrases in dimensions.py that the reveal composer speaks.
This module turns those SAME anchors into a semantic scoring surface: a free
-text response is compared against every construct's positive and negative
neighborhoods, and the result becomes CANDIDATE EVIDENCE — weak by
construction, validated and fused by the one authoritative evidence engine
(signals.apply_evidence), discounted on repetition like every other source,
and always outweighed by explicit correction.

Embeddings when available (cached, versioned by model); a deterministic
lexical fallback otherwise — the semantic layer works with the provider away,
and tests exercise exactly that path. Semantic similarity is supporting
evidence about MEANING; it is never authoritative about the person."""
from __future__ import annotations

import re

from sqlalchemy.orm import Session

from .dimensions import DIMENSIONS, FRAGMENTS, ONTOLOGY_VERSION
from .llm import embeddings as emb

SEMANTIC_VERSION = "sem_v1"

# a semantic reading alone must stay weak: below the default structured
# weight (0.4), far below an explicit correction (1.4)
MAX_SEMANTIC_WEIGHT = 0.35
# |support − conflict| below this is noise, not evidence
MIN_DELTA_LEXICAL = 0.22
MIN_DELTA_EMBEDDING = 0.30

_word = re.compile(r"[a-z]{3,}")
_STOP = {"the", "and", "you", "your", "for", "that", "what", "with", "get",
         "who", "how", "own", "one", "out", "not"}


def construct_anchors() -> dict[str, dict[str, list[str]]]:
    """{construct: {positive: [...], negative: [...]}} — assembled from the
    versioned taxonomy (phrase + fragment per direction), never from a
    hand-maintained answer→trait table."""
    out = {}
    for dim, meta in DIMENSIONS.items():
        frag = FRAGMENTS.get(dim, ("", ""))
        out[dim] = {"positive": [meta["pos"], frag[0]],
                    "negative": [meta["neg"], frag[1]]}
    return out


_ANCHORS = construct_anchors()


def _tokens(text: str) -> set[str]:
    return {t for t in _word.findall((text or "").lower())} - _STOP


def _lexical_sim(text_tokens: set[str], anchors: list[str]) -> float:
    best = 0.0
    for a in anchors:
        at = _tokens(a)
        if not at or not text_tokens:
            continue
        best = max(best, len(text_tokens & at) / len(text_tokens | at))
    return round(best, 3)


def score_text(db: Session, text: str,
               dims: list[str] | None = None) -> list[dict]:
    """Semantic support/conflict of one free-text response against each
    construct's anchor neighborhoods. Returns only readings whose direction
    is clear enough to count as (weak) evidence."""
    text = (text or "").strip()
    if len(text) < 8:
        return []
    targets = dims or list(_ANCHORS)
    vectors = None
    if emb.available():
        anchor_texts = [a for d in targets
                        for a in _ANCHORS[d]["positive"] + _ANCHORS[d]["negative"]]
        vectors = emb.embed_map(db, [text] + anchor_texts)
    min_delta = MIN_DELTA_EMBEDDING if vectors else MIN_DELTA_LEXICAL
    ttoks = _tokens(text)
    out = []
    for dim in targets:
        anch = _ANCHORS[dim]
        if vectors and vectors.get(text):
            support = max((emb.similarity(vectors[text], vectors.get(a))
                           for a in anch["positive"]), default=0.0)
            conflict = max((emb.similarity(vectors[text], vectors.get(a))
                            for a in anch["negative"]), default=0.0)
        else:
            support = _lexical_sim(ttoks, anch["positive"])
            conflict = _lexical_sim(ttoks, anch["negative"])
        delta = round(support - conflict, 3)
        if abs(delta) >= min_delta:
            out.append({"dim": dim, "support": round(support, 3),
                        "conflict": round(conflict, 3), "delta": delta,
                        "basis": "embedding" if vectors else "lexical",
                        "semanticVersion": SEMANTIC_VERSION,
                        "ontologyVersion": ONTOLOGY_VERSION})
    return sorted(out, key=lambda s: -abs(s["delta"]))


def candidate_evidence(scores: list[dict],
                       exclude_dims: set[str] | None = None) -> list[dict]:
    """Semantic readings → candidate evidence for the authoritative engine.
    Dims another extractor already updated for the SAME response are excluded
    — one response never counts twice on one construct (no double-counting)."""
    exclude = exclude_dims or set()
    out = []
    for s in scores[:4]:
        if s["dim"] in exclude:
            continue
        direction = 1.0 if s["delta"] > 0 else -1.0
        out.append({"dim": s["dim"],
                    "delta": round(direction * min(1.0, abs(s["delta"]) * 1.5), 2),
                    "weight": round(min(MAX_SEMANTIC_WEIGHT, abs(s["delta"])), 2)})
    return out


# ---------------- person ↔ opportunity semantic fit ----------------

def person_texts(profile: dict, nature: list[dict]) -> list[str]:
    """The human's semantic surface: stated capabilities plus measured
    leanings — never a raw transcript."""
    caps = [c["name"] for c in (profile.get("capabilities") or [])
            if c.get("name") and c.get("provenance") != "inferred"]
    return caps[:8] + [d["phrase"] for d in (nature or [])[:5]]


def opportunity_texts(candidate: dict) -> list[str]:
    return [candidate.get("title") or ""] + \
           list(candidate.get("requiredCapabilities") or [])[:6]


def semantic_fit(vectors: dict | None, person: list[str],
                 opportunity: list[str]) -> float | None:
    """Calibrated centroid similarity between the person's semantic surface
    and the opportunity's. None (→ unscored, coverage-renormalized) when no
    vectors are available — the fit is never faked from nothing."""
    if not vectors:
        return None
    pv = [vectors[t] for t in person if vectors.get(t)]
    ov = [vectors[t] for t in opportunity if vectors.get(t)]
    if not pv or not ov:
        return None
    dim = len(pv[0])
    pc = [sum(v[i] for v in pv) / len(pv) for i in range(dim)]
    oc = [sum(v[i] for v in ov) / len(ov) for i in range(dim)]
    return round(emb.similarity(pc, oc), 3)
