# Field Intelligence — architecture

**Surface:** the workspace tile *"See what's changing in my field"* →
`workspace.action_content("whats_changing")` → kind `field_intel`, and
`GET /v1/my-unbify/{sid}/field`. Engine: `app/intelligence/field_intel.py`
(`field_intel_v1`).

Field Intelligence is another surface over the Human Opportunity Graph, not
a news product. The pipeline:

```
USER → CURRENT WORLD → FIELD → EVIDENCE STORES → CHANGE DETECTION
     → RELEVANCE → IMPLICATION → ACTION → PRODUCT ROUTE → OUTCOME
```

## Field derivation

`derive_field` builds the field from the person's own CurrentWorld read:
profession, domain, organization type, geography, direction, and the
person's `domainTerms` (from what they actually said — the engine works for
fields no predefined list has heard of). `ontology.resolve_user_occupation`
is reference resolution only; no occupation match just means the official
signal adapter has nothing to add.

## Sources (pluggable)

`register_adapter(fn)` — an adapter maps `(db, field)` to FieldSignal dicts
built **only** through `make_signal`. Built-ins:

- **Official signal store** — `WIMarketSignal` aggregates
  (`world/signals.py`) with their observation provenance
  (`demand_evidence`), preserved source-class conflicts, and windows.
  Projection citations that carry `growthPct` + `horizon` yield a directional
  signal; a bare level is "Observed —", direction unknown.
- **Job market** — stored `MarketPosting` rows via
  `intelligence/market.py`: 90-day window counts with a real previous-window
  baseline (demand), skill co-occurrence (skills), the single-currency
  salary median (economics). Windows use `posted_at` only.

Source quality reuses `world/sources.py::SOURCE_CLASS_WEIGHT`, mapped to
tiers: **1** official/government (≥0.9), **2** professional body/research
(≥0.7), **3** job market/company/secondary (≥0.45), **4** weak/contextual.
Compliance gating on ingestion is unchanged — this engine only reads stores
the compliance layer already filled.

## Change detection & freshness

Direction ≠ unknown requires a baseline (constructor-enforced). Windows are
30d/90d/12m against the equal previous window; incompatible periods are
never compared. Freshness from the newest observation: fresh ≤7d, recent
≤30d, aging ≤90d, stale beyond, unknown without a date. The payload always
carries `lastCheckedAt`; when the best evidence is aging/stale/missing, the
engine enqueues the existing `WITargetedRefreshRequest` queue and reports
`status: "refreshing"` — stale data is never presented as live.

## Relevance, ranking, routing

Relevance is computed and explainable (`relevance()`): field-term overlap
(generic tokens like "AI" carry no match), capability overlap, AI-leverage
move overlap (linking the signal to a concrete move and its first
experiment), stated-direction match. Ranking =
`0.3·confidence + 0.2·freshness + 0.1·magnitude + 0.4·relevance`, scaled by
novelty (feedback `KNEW_IT`/`NOT_RELEVANT` demote; `USEFUL`/`TELL_ME_MORE`/
`CHANGES_SOMETHING` promote) and actionability. The brief keeps the top 3.

Product routes are evidence-plus-profile conditions, need-first: workflow/
tools/adoption + operating → Suite; regulation/research + team + stated
knowledge complexity → Brain; workflow/regulation + stated build need →
Marketplace; skills/employment + stated job/grow direction → Career.
No condition met → no route.

## Cache & versions

`DiscoveryCache kind="field_intel"`, keyed on profile hash + field identity
+ feedback state; TTL 6h (a changed field or new feedback recomputes
immediately because the key changes). Provenance carries the profile hash
and field terms used, so it is always known which state personalized the
brief.

## LLM boundary

`field_brief_v1` re-phrases each card (`whatChanged`, `whyYou`) from the
structured signal. Output for unknown signal ids is dropped; any number in a
line that does not literally appear in that signal's claim/relevance facts
kills the line (`_grounded`). Deterministic phrasings always exist. See
`field-intelligence-evidence-contract.md`.
