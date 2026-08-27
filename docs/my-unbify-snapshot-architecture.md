# My UNBIFY snapshot — build in the background, read instantly

Date: 2026-08-27. Companion to `docs/my-unbify-performance-audit.md` (the
pre-change audit). The rule this architecture enforces:

```
PAGE LOAD  =  READ
PROFILE CHANGE  =  BUILD / REFRESH
```

## The lifecycle

```
Discover / profile / popup / feedback / correction change
        │
        ▼
workspace_snapshot.request_build          one deduped job per session
        │                                 (scope_hash "wsb:{sid}")
        ▼
IntelligenceJob type=workspace_build      existing Postgres queue
        │                                 (SKIP LOCKED claim, retry ×3)
        ▼
run_workspace_build                       calls the EXISTING engines in
  opportunities → edge                    dependency order; two independent
  ai_leverage → trajectory → whats_changing   branches run concurrently
        │
        ▼
WorkspaceSnapshot row                     append-only, atomically activated
        │
        ▼
GET /v1/my-unbify/{sid}                   one fast read
GET /workspace/{sid}/actions/{tile}       serves the prepared section
```

## What was built

- **`workspace_snapshots` table** (`models.WorkspaceSnapshot`, Alembic 0017):
  per-session versioned rows — `status` (building | ready | stale |
  superseded | failed), `source_hash`, `snapshot_version`, `sections` (tile →
  the exact payload `action_content` used to compute), `section_status`,
  `build_meta` (reason, per-section durations, failures), `built_at`. Index
  on `(session_id, status)` for the page-open query; exactly one row per
  session is ever READY/STALE.
- **`intelligence/workspace_snapshot.py`** — the whole lifecycle:
  - `source_hash(db, session)` — sha256 over the capability-extraction input
    (`profile._extraction_input`, the existing materiality boundary: curated
    facts, free text, strong dims — an analytics timestamp cannot invalidate),
    `my_unbify.signals` (routing facts, team, current world), all artifact
    feedback, engine versions and `CONTENT_BUILD`. Unchanged hash ⇒ a rebuild
    would reproduce the snapshot ⇒ skip.
  - `serve_tile` / `snapshot_state` — the read path. Stale-while-revalidate:
    hash mismatch or age > 6h (the field-intel TTL, the shortest existing
    freshness policy) marks the row STALE, queues a refresh, and serves the
    old content immediately. Missing snapshot returns a `building` shell and
    queues the first build — the request never waits on the pipeline.
  - `request_build` — dedupe key is the session alone, so bursts of changes
    coalesce into ONE pending job that reads the latest state when it runs.
    `force=True` (market sweeps) survives dedupe by stamping the pending job.
  - `run_workspace_build` — the job handler. Skips when the current READY
    snapshot matches the hash and is young (the age guard prevents the
    stale-read → skip → stale-read churn loop, because market evidence lives
    outside the hash). Pre-warms the capability profile once (one LLM call
    that every engine then reuses), builds the two independent branches
    concurrently on per-thread sessions when the gateway is available
    (sequential deterministic path otherwise — tests and LLM outage), carries
    a failed section forward from the previous snapshot marked `stale`,
    refuses to activate when nothing built fresh (the previous snapshot stays
    active), re-checks the source hash before activation so a build of
    outdated state is `superseded`, never served, and re-queued — then
    activates atomically: new row READY + older servable rows SUPERSEDED in
    one transaction.
- **`workspace.build_tile`** — the extracted generation path (the old
  `action_content` live-tile branches). `action_content` for live tiles is
  now snapshot-first; the non-live actions are unchanged.
- **Runner**: `sweep_runner` drains both `live_market_sweep` and
  `workspace_build` (same daemon-thread kick, seconds after enqueue);
  `world/worker.py` HANDLERS gained `workspace_build` so the Render cron
  drains as backstop. No new infrastructure.
- **Triggers** (event-driven invalidation, §42): chapter transitions
  STORY_COMPLETE / MATERIALIZATION / DISCOVER_WORKSPACE (prebuild — the
  space exists before the person arrives), workspace/materialization answer
  submission, popup answers, artifact feedback, user corrections
  (`knowledge.cascade_invalidate`), completed market sweeps (`force`), and
  any stale/missing read.
- **API**: `GET /v1/my-unbify/{sid}` — status + every prepared section in one
  payload (`?data=false` for status only). `workspace_summary` ships a
  `snapshot` block, which also makes the workspace open the return-visit
  refresh checkpoint (§28).
- **Frontend** (`discover.js`): the workspace header whispers
  "Updated N ago" / "Updating from your latest Discover activity…"; a
  `building` tile renders a shaped skeleton and polls (3s, capped) until the
  build lands, then swaps in place; a `stale` tile renders its content
  immediately with a quiet "Updating your space…" line. No blocking spinner
  anywhere.

## What deliberately did NOT change

- The engines stay authoritative (§49): pipeline, edge, ai_leverage,
  trajectory, field_intel and their own `DiscoveryCache` layers are untouched
  — the build calls them in dependency order so their caches do the
  fine-grained dedup (an unchanged section costs zero LLM calls), and their
  deterministic fallbacks keep the snapshot complete through LLM/Apify
  outages. Apify stays a background job; the LLM is never called from a page
  request.
- `my_unbify.routes` (the activation layer) stays computed per request — it
  is pure in-memory and must reflect a popup answer in the same response.
- The dedicated engine endpoints (`/my-unbify/{sid}/field` etc.) still
  compute directly; the tiles the user actually opens go through the snapshot.

## Tests

`tests/test_workspace_snapshot.py` — the spec's mandatory battery: first
open shells + exactly one job (and dedupe under repeat), ready snapshot
serves with every engine entry point monkeypatched to explode, 20 opens → 0
builds, material change → stale served immediately + one queued refresh →
converges to ready, three changes coalesce to one job, broken engine keeps
the previous snapshot and records the failure, duplicate build skips instead
of double-activating, mid-build profile movement supersedes the build and
re-queues, LLM+Apify outage still yields a fully structured snapshot,
aged-snapshot TTL refresh really rebuilds (no skip-churn), engines share one
extracted profile and one leverage field, and the workspace summary carries
the snapshot status. Full suite: 383 passed.
