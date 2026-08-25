# Workspace latency audit

Date: 2026-08-25. Reported symptom: opening workspace tiles "consumes huge
time, sometimes gets runtime [errors]". The dev/prod database is remote, so
every avoidable query is a full network round trip — the audit counts round
trips and serial model calls per tile open.

## Where the time actually went

### 1. Candidate generation: ~130 round trips per pass (worst offender)

`world/matching.generate_candidates` looped over all 34 active occupations
and, per occupation, issued:

- `ontology.occupation_capabilities` — 1 query (all 34 occs, before the fit
  filter),
- `signals.signal_for` × 2 constructs (demand, self-employment) — 1–2
  queries each (geography fallback doubles the miss case),
- `_license_gate` — 1 query per regulated occupation.

≈ 34 + N_passing × (3–5) ≈ **130+ round trips per pass**. At 100–200 ms RTT
to the remote Postgres that alone is **13–26 s** — before any LLM call. (The
transitions-table version of this same bug was fixed earlier — the comment at
`matching.py:96` records it — but capabilities, signals and licenses kept the
per-row pattern.)

### 2. The explore tile ran that sweep TWICE per open

`action_content("explore")` called `_latest_lives(refresh=True)` →
`matching.recommend` → full `generate_candidates` (floor 0.18), then
`explore.possibilities` → full `generate_candidates` **again** (floor 0.06).
Two full sweeps ≈ 260+ round trips ≈ **26–50 s** per open. This is the
timeout profile the user hit.

### 3. Five serial LLM explanation calls on the radar

`pipeline.run` explained the top 5 recommendations one after another —
five model round trips back to back (up to ~90 s worst case on a slow
gateway) on a first open, after the profile-extraction (25 s budget) and
candidate-generation (30 s budget) calls it already has to make.

## Fixes shipped

1. **Batched candidate generation** (`matching.py`, `signals.py`): all
   capabilities, all license requirements, and all signals for both
   constructs are prefetched in **4 queries total** (`signals_bulk`
   preserves the exact-geo-then-global fallback in memory). Per-pass round
   trips: ~130 → **~8**.
2. **Single-sweep explore** (`workspace.py`, `matching.recommend(gen=)`,
   `explore.possibilities(gen=)`): one wide sweep (floor 0.06) serves both
   the ranked map (ranking floor applied in memory) and the long list.
   Per-open sweeps: 2 → **1**.
3. **Concurrent explanations** (`pipeline.py`): the top-5 explain calls run
   in a thread pool (each with its own short-lived session for LLMCall cost
   logging); wall time for the block drops from the sum of five calls to the
   slowest single call (≤ its own timeout).
4. The new **"Where my experience transfers" tile** serves the ranked
   ten-field list directly from one batched sweep — no LLM, no blocking
   refresh — so it opens in sub-second time like the Edge.

5. **Batched provenance for the long list** (`explore.py`,
   `signals.demand_evidence_bulk`): the ten-row list was re-querying
   `signal_for` + two evidence queries per demand-known row (~20 round
   trips); now one signals fetch + one evidence fetch for the whole list.

Combined effect on the explore tile: ~260 remote round trips + duplicated
ranking → ~12 queries + one in-memory filter. On the radar: first-open
LLM wall time bounded by extract + generation + one explain timeout instead
of extract + generation + five.

## Measured (against the real remote dev DB, 2026-08-25)

| Operation | Before fixes (est. from query counts × ~200 ms RTT) | After (measured) |
|---|---|---|
| `generate_candidates` (wide sweep) | ~130+ round trips ≈ 15–30 s | **1.8 s** |
| "Where my experience transfers" open | n/a (was a blocking live-refresh tile) | **2.3 s** |
| "Explore my possibilities" open | 2 sweeps + per-row provenance ≈ 25–50 s → runtime timeouts | **4.3 s** |

The remaining ~4 s of the explore open is one batched sweep (1.8 s) plus the
ranked-map persistence writes (RecommendationSet + Opportunity rows +
snapshot, each a remote write). If it needs to go lower, the next step is
skipping re-persistence when the facts fingerprint is unchanged — noted, not
done, because market snapshots are not part of the fingerprint and a stale
map must not be silently re-served.

## Still worth doing (not in this change)

- `evidence.official_evidence` / `live_evidence` issue a handful of queries
  per candidate (~14 candidates) inside `pipeline.run` — batchable the same
  way if radar first-open latency still matters after this round.
- `ontology.detect_occupation_in_text` loads the whole alias table per call
  (journey path, small table — fine today).
- `live_analysis` tiles (`whats_changing`, `independent_paths`) can trigger
  synchronous Apify-backed refreshes; they stay Coming soon until that path
  gets the same defer treatment as the radar's market sweep.
