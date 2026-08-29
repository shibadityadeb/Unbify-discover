# Field Intelligence — the evidence contract

Every user-visible factual claim in the field brief obeys one contract:

```
Claim → Evidence → Source → Observation date → Confidence
```

Enforced structurally in `app/intelligence/field_intel.py`:

1. **No source → no claim.** `make_signal` is the only constructor of a
   FieldSignal, and it returns `None` without at least one named source.
   Adapters cannot bypass it; anything not built through it never reaches
   the brief.
2. **No baseline → no trend.** If `baseline` is absent (or its previous
   window is empty), the constructor forces `direction="unknown"` and
   `magnitude=None`, whatever the caller passed. A single observation is
   phrased "Observed —", never "growing".
3. **No market claim without a window.** Demand numbers carry metric,
   window (30d/90d/12m or a projection horizon), comparison baseline and
   source — the same honesty invariant the opportunity engine enforces.
4. **Corroboration is counted honestly.** Identical sources are deduped;
   `corroboration` distinguishes `single_source` from `multi_source`
   (distinct source classes), and diversity raises confidence.
5. **Conflicts are preserved, never averaged.** Disagreeing source classes
   (from `WIMarketSignal.conflicts`) set `status="contested"`, cap
   confidence, add "Evidence is mixed.", and both readings ship in the
   source inspector.
6. **Freshness is stated.** fresh / recent / aging / stale / unknown from
   the actual observation date; aging and stale evidence discounts
   confidence and triggers a background refresh — the UI shows
   last-checked, never fake liveness.
7. **Confidence has no fake precision.** Outward labels are
   high confidence / moderate confidence / limited evidence /
   insufficient evidence; the numeric value stays internal.
8. **Insufficient is a first-class answer.** No relevant signals →
   `insufficient: true` with an honest note and a queued refresh — the
   space is never filled with invented trends.

## The LLM's position

The model receives only already-verified signals (id, claim, type,
direction, window, computed relevance facts) and may return one readable
line per signal. The caller validates:

- unknown signal ids → dropped (the model cannot add a signal);
- any number not literally present in that signal's claim/facts → the whole
  line is rejected (`_grounded`), deterministic phrasing takes over;
- source fields in model output are ignored entirely — sources only ever
  come from the evidence system.

Tested adversarially in `tests/test_field_intelligence.py`: an LLM that
invents statistics, sources, market growth or regulation cannot get any of
it on screen.

## Feedback as evidence

`POST /v1/discover/sessions/{sid}/intelligence/feedback` with
`subjectKind="field_signal"` and answers USEFUL / NOT_RELEVANT / KNEW_IT /
TELL_ME_MORE / CHANGES_SOMETHING. Answers enter the evidence ledger and the
next brief's ranking (novelty/relevance), and they are part of the cache
key, so a new answer always recomputes.
