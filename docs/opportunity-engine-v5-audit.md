# Opportunity Engine V5 — root-cause audit

Date: 2026-08-25. Symptom (real physician test): the Radar surface ranked
`Physician, Security Engineer, Vocational Trainer, Registered Nurse, School
Teacher, Plumber` side by side; the generative surface produced
domain-relevant but transition-heavy titles ("Doctor to Clinical Informatics
Specialist") for a person who never asked to transition.

## Call graph (as of V4)

Two engines feed the user-facing surfaces:

```
A. intelligence pipeline (radar / "opportunities" tile)
   profile.extract → candidates.generate (LLM | fallback shapes | canonical
   catalog | ontology edges | emerging clusters) → per-candidate:
   relationship + fits + market evidence → ranker (14 weighted components,
   coverage-renormalized) → sort (conflict last, then score) → explain

B. world matching (map lives, long list, transfer tile)
   user_capability_vector → generate_candidates over ALL active occupations
   (fit floor) → matching.rank (factor sum) → top 3 lives
   explore.possibilities → same sweep at floor 0.06 → _score → top 10
```

## Root causes, exactly

### 1. Engine B is occupation-first by construction

`world/matching.generate_candidates` enumerates the occupation ontology and
scores `capability_fit` per occupation. `matching.rank` (`matching.py:173`)
then sums factors in which **nothing represents the person's current world
beyond an `isCurrentField` bonus (0.7)**:

- `capability_fit × 1.4` — a physician's patient-care/communication/
  troubleshooting capability vector overlaps *any* people-facing or
  systems-facing occupation a little, and 1.4× amplifies it;
- `ai_leverage = 0.15·augmentation − 0.2·exposure` — the AI-era occupations
  (Security Engineer et al.) carry the highest curated augmentation figures,
  so they collect a bonus **for being tech**, independent of the person;
- no continuity factor, no world-relationship factor, no penalty for a
  new-world occupation offered to someone who said they're staying.

`explore._score` (`explore.py:76`) is the same shape: `fit×2 + aiEdge×0.8 −
exposure penalty + demand` — world-blind. This is the exact list in the
screenshot: top-10 by capability fit and AI posture over 34 occupations.

### 2. Engine A ranked everything in one pass and hoped

V4 added `domainRelationship`, `currentWorldFit` (weight 0.08) and a
conflict-last sort — real improvements, but structurally still:

```
generate everything → rank everything → hope current-world wins
```

- **No eligibility stage.** A candidate requiring a career transition against
  an explicit preserve statement was *down-sorted*, never rejected; with few
  candidates it still surfaced.
- **No space separation.** The payload was one flat ranked list; "strongest
  moves from where you stand" and "credible futures" were indistinguishable.
- **Canonical retrieval leak** (`candidates._canonical_candidates`): Engine
  B *persists* its occupation cards as `Opportunity` rows
  (`world_<occ>_<pathway>`, `matching.py:268`); Engine A's catalog retrieval
  then picks them up by *psychological-dimension* fit only — occupation
  cards re-entering the radar through a side door with no world gate.
- **Ontology-edge fallback** (`candidates.py` adjacency edges): edges are
  proposed as `career` candidates with no transition framing — for a nurse,
  `Vocational Trainer` appears as a peer of practice growth.

### 3. Semantic/AI/market factors could outvote direction

All ranking was one weighted mean. `semanticFit + aiLeverage + marketDemand
+ yoyGrowth + emergingAlignment` sum to 0.37 of weight — with coverage
renormalization on sparse evidence, a high-semantic high-AI wrong-world
candidate could beat a moderate right-world one. Nothing *structural* said
"similarity never overrides world relationship" (spec §36).

### 4. Transition framing was baked into titles

The generative prompt allowed "Doctor → X" shaped candidates regardless of
continuity; the opportunity and the path to it were one string (spec §25-27).
An "AI-enabled clinical research" opportunity for a practicing physician
could only exist as "transition into AI research".

### 5. First experiments ignored the opportunity shape

- `workspace._life_payload` (`workspace.py:193`): hardcoded
  `"Give {title} two honest hours this week…"` for every life card.
- `explain._fallback`: `"Spend two hours this week closing the {gap} gap"` —
  gap-driven, never shape-driven. A practice-growth opportunity and a career
  transition got the same homework.

### 6. "CAREERLeverage"

The literal string exists nowhere in the current codebase (searched web +
api). The five-futures path label "Leverage" and the `fitVector.leverage`
component are already occupation-neutral ("what you already hold that
compounds"). The screenshot label came from an older deployed build; no code
change needed beyond confirming the concept stays neutral.

## What V5 changes (see opportunity-engine-v5-architecture.md)

1. A **space selector** (continuity + direction + confidence → weights over
   CURRENT_WORLD / ADJACENT / NEW_WORLD) runs before ranking.
2. A real **eligibility stage**: transition-requiring candidates against
   explicit preserve are rejected pre-ranking, with recorded reasons —
   semantic similarity, AI leverage and demand are never consulted.
3. The radar payload carries **spaces** (primary current-world, secondary
   adjacent, optional exploration) — flat score order can no longer put a
   new-world card above the primary space.
4. Engine B gets a **world-continuity factor** in `matching.rank` and a
   **relationship column + world-aware ordering** in the long list.
5. **First experiments follow the opportunity shape.**
6. The generative prompt forbids transition-framed titles for preserve-mode
   users; the deterministic eligibility gate enforces it regardless of what
   the model returns.
