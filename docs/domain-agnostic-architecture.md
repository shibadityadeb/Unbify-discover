# Domain-Agnostic Human Intelligence (V4) — Architecture

Date: 2026-08-25. Companion to `domain-bias-analysis.md` (the audit). The
correction this ships: UNBIFY stops asking "what should this person become?"
by default and starts from "what is this person trying to do with the
professional life they already have?" — profession-agnostic at the human
layer, domain-aware at the opportunity layer. No profession lists, no
per-profession flows: the same core infers PRESERVE+GROW for a clinic-owning
doctor and SWITCH for the same doctor who wants out.

## The core model

```
HUMAN INTELLIGENCE (unchanged)      CURRENT WORLD (new, world_v1)
 43 dims, evidence, uncertainty      identity · continuity · direction
            └──────────────┬──────────────┘
                    CHANGE DIRECTION
                           ↓
            candidates → domain_relationship
                           ↓
        ranking (+ currentWorldFit) + hard guardrail
```

### `intelligence/current_world.py` (new)

Three deterministic reads over stored facts, `world_v1`:

- **identity** (ProfessionalIdentity): `primaryRole`, `secondaryRoles`
  (multi-role, spec §17 — `practice_owner` beside the profession, never
  instead of it), `domain`, `organizationType`, `ownership`, `domainTerms`
  (tokens from what the person actually said — this is why an unseeded
  profession works), confidence + sources.
- **continuity** (`career_continuity_preference`): preserve_current_profession
  / mostly_preserve / open_to_adjacent / open_to_transform /
  actively_wants_switch / unknown, with confidence, sources, and an
  `explicit` flag. **Explicit statements are authoritative** and correctable
  — the latest one wins.
- **direction** (ChangeDirection): target × direction × horizon, from stated
  intent and continuity, never from traits.

Plus the opportunity-space operators:

- `relationship(candidate, world)` → `within_current_domain` /
  `adjacent_to_current_domain` / `new_domain` / `unknown` — lexical over the
  person's own domain terms (generic tokens like "AI", "specialist",
  "consultant" excluded so nothing is "within your world" by buzzword).
- `fit(candidate, world)` → the `currentWorldFit` ranking component:
  preference × relationship lookup, coverage-flagged (unknown world =
  unscored, never low).
- `switch_conflict(rel, world)` → the hard guardrail (spec §22).

### Capture layer

- `interpretation.py`: three new fact keys — `runs_own_practice`,
  `practice_kind`, `career_continuity`. "I run my own clinic" now yields
  practice ownership + status `practice_owner` (the profession survives);
  the old path collapsed it into `founder` and stored nothing else.
  Continuity regexes check preserve-forms first, so "I don't want to leave
  medicine" can never match as a wish to leave. `career_continuity` is the
  one updatable fact (latest explicit statement wins). The LLM extraction
  contract (`free_text_interpretation_v1`) mirrors all of this.
- `professional.py`: status ontology gains `practice_owner`; domain detection
  is most-evidence-wins (no more first-match "software" hijacking every
  "engineer"); keyword reference extended (legal, hospitality, architecture,
  research, agriculture — still only a reference, the LLM path normalizes
  unknown professions).
- `catalog.py`: `al_status` gains "Running my own practice — clinic, firm,
  studio, shop" with **zero trait signals** (status is context, spec §8/§42);
  `sc_practice_stage` replaces the unanswerable SaaS stage ladder for
  practice owners; `sp_years` includes them.
- `insights.py` / `situation.py`: the direction question and the ambition
  fallback both offer "growing what I already do/run" — the previously
  unrepresentable answer.

### Intent (`opportunity_profile.py`, still intent_v1 semantics)

- Two new intents: `grow_current` (from stated direction or explicit preserve
  continuity — confidence 0.9, outranks the operating→independence
  inference) and `career_switch`.
- `intent_fit` reads `candidate["domainRelationship"]` when a grow/switch
  intent is present: grow → within 0.95 / adjacent 0.6 / new 0.15; switch →
  inverted. The "actively leaving employment" 0.35 career penalty is never
  applied to someone whose stated direction is growing what they run —
  the exact bug that told a clinic owner they were leaving employment.

### Opportunity engine

- `candidates.py`:
  - The LLM generator receives `current_world` (identity + continuity +
    direction) with an authoritative instruction: preserve-mode candidates
    must stay in-domain; "build/grow/scale" mean what they mean in the
    person's domain (spec §13, §23, §46).
  - Deterministic fallback: six **domain-neutral growth shapes**
    (practice_growth, operational_improvement, service_expansion,
    team_building, specialization, technology_enablement), parameterized by
    the person's own world — the same shapes serve a clinic, a firm, a
    studio, a restaurant (spec §24-25). The five "{domain} × AI" templates
    still exist but are now **conditional** on technical evidence in the
    profile or openness to switching (spec §26) — never the default.
  - Candidates carry an internal `shape` (opportunity-shape ontology, §15,
    never shown to users).
  - `_PATHWAY_TO_TYPE` now covers `world/matching.py`'s vocabulary
    (`practice_ownership`, `contracting`, …) so materialized opportunities
    stop falling through to "career" and bypassing the intent gate.
- `queries.py`: continuity-aware — preserve-mode sweeps ask about the
  person's own field (occupation, industry, senior/manager variants); the
  " AI"/" automation" suffixes attach only when the profile is technical or
  the person is open to leaving (spec §44-45). This breaks the AI-postings
  feedback loop the audit found.
- `ranker.py`: 14th component `currentWorldFit` (0.08), coverage-flagged like
  the V3 components; weights renormalized to sum 1.0 (test-enforced).
- `pipeline.py`:
  - reads the world once, threads it through generation, queries, and every
    candidate (`domainRelationship` attached before the fits run);
  - `_path` fix: within-domain + preserve ⇒ **evolution**, whatever the AI
    leverage or business shape — the leverage path no longer pre-empts a
    continuity the person asked for;
  - **hard guardrail**: with explicit preserve continuity, `continuityConflict`
    recs sort below every non-conflicted rec — visible at the bottom, never
    silently deleted, never at the top;
  - payload ships `profile.currentWorld` and per-rec `shape`,
    `domainRelationship`, `continuityConflict`.

## Honesty invariants (unchanged and extended)

- Unknown world ⇒ `currentWorldFit` unscored (coverage renormalization), not
  low. No continuity statement ⇒ no conflict flags, no growth-shape forcing.
- The LLM normalizes ("I run my own practice" → ownership) but never decides
  direction: continuity and the guardrail are deterministic over stated
  facts. LLM output outside `ALLOWED_FACT_KEYS` is still discarded.
- Profession supplies zero trait signals (the practice_owner status option
  carries none; a test enforces it).

## Measurability (spec §48-49)

`continuityConflict` + `domainRelationship` on every stored recommendation
make the two critical metrics computable from `RecommendationSet` /
`DiscoveryCache` history:

- **wrong_direction_rate**: share of sessions with explicit preserve whose
  top-3 contained a `new_domain` rec (post-V4 this should be ~0 by
  construction; the metric guards regressions).
- **technical_bias_rate**: share of non-technical profiles (no
  technical_skills/ai_experience/works_with_software) whose top-3 contained
  a `technology_enablement`/AI-shaped rec.

A diagnostic report over these is follow-up work, as is: balancing the
21/21-tech `PROJECTION_OBSERVATIONS` seed evidence, transition edges for
non-software occupations, a licensing gate in the intelligence ranker, the
currency-blind `economic` normalizer, and the `edge.py` "beyond one-to-one
work" framing (all catalogued in `domain-bias-analysis.md`).

## Test coverage

`tests/test_domain_agnostic.py` — 23 tests: the four canonical users A-D
end-to-end (doctor-preserve, doctor-switch, lawyer-grow, engineer-switch),
same-profession/different-intent divergence (§41), same-traits/different-
world divergence (§40), the guardrail, correctable continuity, the
engineer-keyword domain fix, no-trait-stereotyping, unknown-stays-unknown,
weights sum, and `_path` precedence. Full suite: 280 passed.
