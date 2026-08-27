# My UNBIFY performance audit

Date: 2026-08-27. Pre-implementation audit for the snapshot lifecycle change:
My UNBIFY must be **built in the background when the user's state changes and
read instantly when opened** — never regenerated on page visit. This document
records what the current code actually does on open, where the cost lives,
and which existing infrastructure the snapshot layer must reuse.

## 1. The request path today

"My UNBIFY" is the `workspace` scene inside `apps/web/discover.js` (rendered
by `renderWorkspace`, `discover.js:925`). Opening it fires **three
sequential** requests (resume path, `openAuditPage` `discover.js:2489`):

```
GET  /v1/auth/me                     ~2 indexed queries
GET  /v1/discover/sessions/{id}      1 PK fetch
POST /v1/discover/sessions           workspace_summary
```

`workspace_summary` (`workspace.py:415`) is **already a cheap read**: pending
questions, action ranking and `my_unbify.routes` are pure in-memory; the only
I/O is two `MaterialObject` queries. No LLM, no Apify, no embeddings. Total:
~4 indexed queries. The page shell is not the problem.

## 2. Where the cost actually lives: the five tiles

Every live tile (`LIVE_TILES = {edge, opportunities, ai_leverage, trajectory,
whats_changing}`, `workspace.py:447`) generates its intelligence **on first
click** via `GET /v1/workspace/{sid}/actions/{id}` → `action_content`
(`workspace.py:297`). The tile IS the page content — so "opening My UNBIFY"
in practice means paying one or more of these cold paths:

### `opportunities` → `intelligence/pipeline.run` (worst single path)

Cold-cache sequence (cache: `DiscoveryCache kind="recommendations"`, keyed on
`profile_hash`, TTL 24h):

```
profile extract        1 LLM call  capability_extraction_v1   timeout 25s
candidate generation   1 LLM call  opportunity_generation_v1  timeout 30s
2 batched embedding calls                                     timeout 12s each
per-candidate loop     ~14 × (4-5 evidence queries
                        + 1000-row market_postings scan
                        + 6 window COUNT queries)             ≈ 140+ queries
explanations           5 concurrent LLM calls                 timeout 15s each
```

Worst-case LLM wall clock ≈ 70s before the explain fan-out. Apify is already
deferred (`sweep="defer"` enqueues `live_market_sweep`, `pipeline.py:157-172`)
— live sweeps never block the request, by design.

### `edge` → `intelligence/edge.derive`

Runs **the entire `pipeline.run` as a side effect** (`edge.py:154`) to read
three titles, plus its own rarity query (up to 2000 postings) and one
`edge_naming_v1` LLM call. Cold edge = cold radar + one more model call.

### `ai_leverage` → `intelligence/ai_leverage.field`

Profile extract + pure move generation + 1 LLM call (`ai_leverage_naming_v1`).
Cache has **no TTL** (permanent per fingerprint) — cheap on a hit.

### `trajectory` → `intelligence/trajectory.horizons`

Structural flaw: `profile_svc.extract` and the **whole `ai_leverage.field`
build run before its own cache is consulted** (`trajectory.py:362-379`), so
even a trajectory cache *hit* pays for its prerequisites. Cold: + 1 LLM call
(`trajectory_naming_v1`). Its fingerprint embeds the recommendations/growth
cache **row ids** and the leverage field's `computedAt` — so any upstream
recompute cascades into a trajectory recompute.

### `whats_changing` → `intelligence/field_intel.brief`

Same pre-cache-check flaw (`field_intel.py:522-542`): profile extract,
`derive_field` (occupation resolution queries) and `my_unbify.signals` run
before the 6h-TTL cache lookup. Cold: calls `ai_leverage.field` for relevance
(`:544`), per-occupation `WIMarketSignal` queries with an N+1 `WISource`
lookup, and one `field_brief_v1` LLM call.

### Cross-tile duplication

- `profile_svc.extract` is called independently by **6 modules** — 6 extra
  round trips per full workspace read even on hash hits; on a miss, tiles
  opened concurrently can race into duplicate `capability_extraction_v1`
  calls (no uniqueness constraint on the profile cache row).
- `ai_leverage.field` has three consumers (own tile, field_intel,
  trajectory); a leverage recompute cascades into both dependents.
- Market evidence is re-read and re-aggregated per feature (field_intel,
  per-candidate `live_evidence`, profile_growth, edge each query
  `market_postings` separately).
- `profile_growth.analyze` (not a tile, but an engine feeding EMERGING) is
  the one surface that still runs **Apify inline on the request thread**
  (`profile_growth.py:373-378`).

## 3. Latency dominance (from the code)

1. **LLM wall clock** — up to ~70s cold radar; edge worse (radar + naming).
2. **Per-candidate DB loop** — ~14 × (10 queries + 1000-row scan) per radar
   recompute, unbatched, against a remote Postgres (~200ms RTT — see
   `docs/workspace-latency-audit.md` for the earlier round of this class of
   bug).
3. **Cascading cold caches** — trajectory → ai_leverage → profile;
   field_intel → ai_leverage → profile; edge → pipeline → profile. Three
   independent fingerprints, so one input change re-derives the chain.
4. **Apify — already off the request path** for the radar (deferred job +
   `sweep_runner` daemon thread); still inline in `profile_growth`.

## 4. What already exists (and must be reused)

- **PostgreSQL job queue** — `world/jobs.py`: `enqueue` with `scope_hash`
  dedupe (identical pending/running scope reused), `claim` via
  `FOR UPDATE SKIP LOCKED`, retry-to-3 then `failed`, `requeue_stuck` (20
  min). Handlers registered in `world/worker.py` `HANDLERS`; drained by the
  Render cron `unbify-worker-drain` every 10 min (`render.yaml:53-73`) and,
  for sweeps, by the in-process `sweep_runner.kick()` daemon thread that
  drains within seconds of enqueue. **No Redis anywhere** (test-enforced,
  `test_realtime_intelligence.py:44`).
- **Per-feature result caches** — `DiscoveryCache(session_id, kind,
  profile_hash, payload)`, append-only, newest-wins; kinds `profile`,
  `recommendations` (24h), `edge` (24h), `field_intel` (6h), `ai_leverage` /
  `trajectory` (no TTL), `profile_growth` (24h).
- **The hash primitive** — `profile.profile_hash` (sha256[:32] of the full
  extraction input) plus per-engine fingerprints folding in their version
  string, routing facts and feedback state.
- **Versioning** — append-only `ProfileVersion` checkpoints
  (`orchestrator._checkpoint_profile`), `MaterializationSnapshot`,
  `AnalysisVersion`, `WIMarketSignal.snapshot_version`. All engine outputs
  carry `_v1` version strings; only field_intel / ai_leverage / trajectory
  fold theirs into cache keys.
- **Latency instrumentation** — `latency.PhaseTimer` + `RequestLatency`
  percentiles; `LLMCall` rows log every model call with cost.
- **Invalidation today is pull-side only**: nothing fires when the profile
  changes — each engine re-hashes on the next request. The only push-side
  invalidation is `knowledge.cascade_invalidate` (user corrections popping
  `_lives`). `events.emit` writes telemetry rows nobody consumes.

## 5. Baseline (what the snapshot must beat)

| Operation | Today (cold) | Today (warm) |
|---|---|---|
| Workspace shell open | ~4 queries, no LLM | same |
| `opportunities` first open | up to ~70s LLM + 140+ queries | 1 cache read |
| `edge` first open | radar cold path + 1 LLM call | 1 cache read |
| `trajectory` open | prereqs **always** run pre-cache | prereq cost even on hit |
| `whats_changing` open | prereqs always run pre-cache, 6h TTL | prereq cost even on hit |

The cold paths are exactly what a user hits after finishing Discover — the
moment the workspace should feel most alive. Warm hits are fine but expire on
wall-clock TTLs, so a returning user re-pays cold paths at request time.

## 6. Implication for the snapshot architecture

- Opening My UNBIFY must become `SELECT latest ready snapshot` — the build
  belongs to `IntelligenceJob` (new type `workspace_build`), enqueued when
  Discover completes / the profile materially changes, drained by the
  existing cron + an in-process kick, deduped per session so bursts coalesce.
- The snapshot is a **materialized view over the existing engines** — the
  build job calls `pipeline.run`, `edge.derive`, `ai_leverage.field`,
  `trajectory.horizons`, `field_intel.brief` in dependency order so their own
  `DiscoveryCache` layers keep doing the fine-grained dedup (unchanged
  sections cost zero LLM calls). No second intelligence system.
- Ordering fixes come free: building pipeline before edge, and ai_leverage
  before trajectory/field_intel, turns today's cascade into cache hits; the
  read path stops calling engines at all, which retires the
  work-before-cache-check flaw on tile opens.
- Staleness: source-hash comparison (profile + routing facts + feedback +
  engine versions) for event-driven invalidation, plus the existing engine
  TTLs for externally-changing market data — served stale-while-revalidate.
- Failure: append-only snapshot rows with atomic activation; a failed build
  leaves the previous snapshot active; per-section carry-forward keeps a
  broken engine from blanking the page.
