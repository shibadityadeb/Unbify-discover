# Opportunity Engine V5 — Architecture

Date: 2026-08-25. Companion to `opportunity-engine-v5-audit.md`. V5 makes the
two product questions structurally distinct while sharing one Human
Opportunity Profile:

- **Opportunity Radar** — *where is the opportunity from the position this
  person already holds?*
- **Explore My Possibilities** — *which possible future is worth exploring?*

No profession is hardcoded anywhere: every mechanism reads continuity,
direction, relationships and ontology structure (work classes, transition
edges, the person's own stated domain terms).

## The pipeline (spec §8)

```
profile → CURRENT WORLD (world_v1) → SPACE SELECTION → candidate generation
   → STAGE 1 eligibility (hard gate, pre-ranking)
   → STAGE 2/3 fit + external value (14 coverage-flagged components)
   → space-tiered ordering → explanation (shape-driven experiments)
```

### `intelligence/spaces.py` (new)

- **Spaces**: `currentWorld` / `adjacent` / `newWorld`, mapped from each
  candidate's `domain_relationship`.
- **`select(world)`** — dynamic weights per space from
  `career_continuity_preference` refined by `ChangeDirection` (unknown
  continuity + grow direction leans current-world without locking).
  `primary` is None when nothing was stated — an undecided person keeps a
  flat, exploratory list.
- **`eligibility(candidate, rel, world)`** — Stage 1, before any scoring.
  A candidate that *requires* a career transition (shape
  `career_transition`/`domain_switch`, or a staged transition into a new
  domain) against an **explicit** preserve statement is **rejected**, with a
  recorded reason. Semantic fit, AI leverage and demand are never consulted
  by the gate, so they can never override it (spec §33/§36/§37).

### Radar (`pipeline.run`)

- Rejected candidates never reach the ranker; the payload ships `rejected:
  [{title, shape, domainRelationship, reason}]` — exclusions are explained,
  not silent (spec §14).
- Every recommendation carries `space`; ordering is
  `(space weight desc, continuityConflict, score desc)` — **a new-world card
  can never outrank the primary space**, whatever its raw score. With no
  stated direction, weights are uniform and score decides (old behavior).
- Payload adds `spaces` (titles per space) and `spaceSelection` (weights +
  basis). The backend is the source of truth for the categories; the UI only
  renders them (spec §13).
- The full explainable `fitVector` (V3/V4) is unchanged — no opaque single
  score (spec §22).

### Engine B — world matching and the long list

- `matching.rank` gains a `world_continuity` factor: with preserve-family
  continuity, an occupation that is neither the person's field nor a
  documented transition takes a −0.75 factor (own field +0.5) — capability
  similarity × 1.4 plus the AI-posture bonus can no longer carry a
  different-world occupation past someone who is staying. With a stated
  switch the sign flips gently. Factors remain in the explainable breakdown.
- `explore.possibilities`:
  - **Two-pass relationship**: pass 1 marks rows inside the person's world
    (own occupation, or lexical match against their own domain terms); the
    *work classes* of those rows define adjacency in pass 2 (a clinical
    world makes other clinical occupations adjacent; a trade world, other
    trades) — ontology structure, never occupation names.
  - **Structural tier ordering** (spec §36): space tier first, score within
    tier — additive nudges were provably insufficient (the adversarial test
    reproduced the exact physician screenshot against them).
  - **Weight-allocated slots** (spec §9-10): a space with weight < 0.2 keeps
    `max(1, round(w × 10))` rows — a preserver sees one "further beyond"
    row, a switcher sees one old-world row; nobody sees a flood.
  - Every row ships `relationship`; `groups` (stayAndGrow / expand /
    explore) is backend-derived for the UI.

### Opportunity vs path (spec §25-27)

The generative prompt now instructs: model the opportunity separately from
the path — for preserve-mode users the same underlying opportunity is
expressed as the current profession upgraded ("AI-enabled clinical
research"), never "Doctor to X"; transition shapes are for stated switchers.
The deterministic gate enforces this regardless of what the model returns
(an LLM candidate gets no special trust — spec §43.10).

### First experiments follow the shape (spec §23)

- `explain._SHAPE_STEPS`: 13 shape-specific experiment templates
  (practice_growth → find the binding constraint; operational_improvement →
  map one workflow's friction; technology_enablement → one repetitive
  workflow, tool assists, judgment stays; career_transition → one day of
  shadowing). Profession-free; the person's domain gives them meaning.
- Life cards (`workspace._life_payload`) use the pathway-specific
  `_written_step` instead of the "two honest hours" template.

### "CAREERLeverage" (spec §24)

The literal string does not exist in the current codebase; the `leverage`
concept (`fitVector.leverage`, the five-futures "Leverage" path) already
means "how much existing capability, experience and context compounds here"
and applies to practices, businesses and roles alike. The stale label came
from an old deployment.

## Adversarial guarantees (tested)

| Test | Guarantee |
|---|---|
| §37 | Synthetic Security Engineer (AI 0.95, official high-growth market evidence, semantic bait) never leads for a preserving physician — lands in `newWorld` space below the practice-growth card |
| §38 | The *same* candidate leads for the *same* physician once continuity is `switch` — no suppression, no profession logic |
| §33 | A generated transition candidate under explicit preserve is rejected pre-ranking with a reason; under switch it flows through |
| §16 | Physician improve / leave / unsure → different primaries (currentWorld / newWorld / none) |
| §17 | Lawyer-grow and architect-grow share `practice_growth` shape with different concrete titles |
| §41 | "Marine biologist running a research consultancy" (absent from every seed) gets a current-world growth map |
| §14 | HTTP-level: `/intelligence/recommendations` for the preserve physician — primary space populated, top-3 all currentWorld, rejections carry reasons |

Full suite: 300 passed. Existing V1–V4 behavior intact (the one intentional
change: possibilities/transfer ordering is now world-tiered when continuity
is known; unknown continuity keeps the previous pure-score order).

## Metrics now computable from stored payloads (spec §40)

- `wrong_direction_rate` / `unnecessary_transition_rate`: recs with
  `continuityConflict` or rejected-transition entries per session.
- `occupation_first_failure_rate`: new-world rows ranked above same-world
  rows in possibilities payloads (structurally 0 post-V5).
- `opportunity_shape_diversity`: distinct `shape` values per radar payload.
- `current_world_relevance`: share of top-3 in the primary space.
