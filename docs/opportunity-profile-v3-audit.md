# Opportunity Profile V3 — Audit

Verified from code after PR #6. Dated 2026-08-24. Alembic 0016; versions:
dims_v1 · sig_v2 · sem_v1 · intent_v1 · readiness_v1 · leverage_v1 ·
outcome_v1.

## The eight dimensions, before V3

| Dimension | Existed? | Where / how | Gap |
|---|---|---|---|
| PREFERENCE | **Yes, fully** | 43-dim latent state (sig_v2): evidence-derived, uncertain, corrected, persisted on the session, drives disposition fit + policy | none |
| CAPABILITY | **Yes, mostly** | extracted capabilities with stated/inferred provenance and tempered confidence; never inferred from liking (test-pinned) | per-capability evidence counts stay in the ledger, not denormalized |
| INTENT | **Partial** | `entrepreneurial_intent` enum from facts; the workspace direction question (`_direction_intent`: job/business/unsure) — an EXPLICIT statement — existed but never reached ranking | **closed**: `intent_read` (intent_v1) with strength, confidence, horizon, sources; `intentFit` ranks |
| READINESS | **Partial** | economics dims measured (time/capital/urgency); catalog hard filters used them; the intelligence pipeline did not | **closed**: `readiness_read` + `readinessFit` |
| CONSTRAINT | **Yes** | hard gates: entrepreneurial-intent gate, catalog `hard_filters` (capital/time), geography; soft preferences rank via disposition | none new; documented split hard vs soft |
| LEVERAGE | **Partial** | leverage-family dims measured; used by workspace lives ranking, NOT by the pipeline | **closed**: `leverage_read` + `leverageFit` with drivers ("why THIS person") |
| BEHAVIOR | **Yes** | feedback/calibration/latency as calibrated evidence sources; DiscoveryFeedback existed but fed nothing forward | **closed-lite**: "DEFINITELY" answers now evidence intent |
| OUTCOME | **Partial** | Outcome, ExperimentRun (outcomes = strongest evidence), events, rewards — no versioned ontology, no queryable chain | **closed**: outcome_v1 levels + `outcomes.chain` |

## Longitudinal state, before V3

Sessions persist and resume (id + auth claim); dims/contradictions/
corrections live on the session; `ProfileVersion` checkpoints at chapter
boundaries with dims, contradictions, corrections, practical context and
evidence counts. **Gap closed**: `profile_delta` compares live state against
the latest checkpoint — moved dims (with their evidence-source mix), new
contradictions, intent changes, evidence added. Internal endpoints:
`/internal/profile/{id}/delta`, `/internal/profile/{id}/outcomes`.

## Key distinctions, now test-pinned

- **Preference ≠ intent**: an autonomy/originality/ambiguity profile with
  stated direction "job" gets `intentFit ≤ 0.15` for business shapes (§18 —
  stated intent overrides trait fit, both directions).
- **Preference ≠ capability**: "reads about AI" with a claimed ML capability
  → provenance `inferred`, confidence tempered.
- **Intent ≠ readiness**: identical business intent with strapped
  time/capital/urgency ranks the same shape ≥0.3 lower on readiness.
- **Unknown ≠ low**: every V3 read is coverage-flagged; unmeasured
  dimensions are unscored and renormalized away, with a named note.
- **Leverage is computed**: asset strength × shape relevance × confidence,
  with inspectable drivers.

## Ranking (score v3)

13 coverage-flagged components (weights sum 1.0, published per breakdown):
capability, market, growth, AI leverage, human advantage, feasibility,
emerging alignment, disposition, semantic, **intent (.07), readiness (.05),
leverage (.05)**, economic. Every rec also ships `fitVector` — the §38
named vector (capability / preference / intent / readiness / leverage /
semantic / market / timing) — and the explainer receives it (§39 substrate
for why-you / why-this / why-now / what's-missing / what-next, joining the
existing whyFitsYou / whatToLearn / whyMarketMoves / firstStep contract).

## Honest limitations

- **Outcome data volume is near zero.** Instrumentation and the chain are
  in place; no outcome-trained ranking, no outcome-calibrated confidence —
  per §25/§36 that stays offline until DR-grade evidence exists.
- Intent horizons are coarse (now / 3mo / future / unknown) and derived
  from a small source set; more direction-level questions would sharpen it.
- Recency rules (§33) beyond the existing evidence recency stamp are not
  implemented — per-construct decay needs longitudinal data to be anything
  but arbitrary; documented as future work, not guessed at.
- Product routing (§21) beyond the workspace's evidence-based
  ProductRouteRecord is out of scope in this repo.
