# Dynamic intelligence UI — the presentation model

The intelligence payloads are dynamic: any section may be missing, any list
may hold 1 or 14 entries, any generated line may be short or long. The UI
therefore renders through a thin presentation layer that decides **how much
room each piece earns** — and never decides ranking, truth, evidence, or
recommendation validity. No backend intelligence changed for this.

```
IntelligencePayload  →  PresentationModel  →  Adaptive components
   (what exists)        (weight/state)         (content-sized)
```

Implemented in `apps/web/discover.js` (the materialization renderer and its
helpers) and `apps/web/discover.css` (the `dx-mat-*` system).

## Layout

- `.dx-mat-columns` is an importance-aware CSS grid
  (`repeat(auto-fit, minmax(min(340px,100%), 1fr))`, `align-items: start`):
  every panel is exactly as tall as its content — no fixed heights, no
  stretching to match a neighbor, no reserved space for absent sections.
- **Weight comes from content**: `matWeigh(section, count)` gives a dense
  grid (≥4 entries) the full row (`.wide`); thin lists share a row
  (`.compact`); informational states are deliberately small (`.slim`,
  dashed). DOM order is reading order — no masonry.
- Sections that don't exist in the payload are simply never built; the grid
  collapses naturally. Mobile (≤700px) is one column in the same priority
  order.

## Components and their states

- **Uncertainty list** (`unknownList`) — one compact row per unknown, first
  4 visible, the rest behind an accessible **Show N more** button; each
  explanation clamps to two lines and expands on click/Enter/Space
  (`role="button"`, `aria-expanded`). An unknown list can no longer
  dominate the page.
- **Market block** (`marketBlock`) — three honest states, each sized to what
  it is: verified readings with per-row provenance (sources · freshness);
  readings present but none usable (`.limited`, rows visibly weaker — the
  abstention stays verifiable); and **no evidence**, which renders as a
  small dashed informational card ("Not enough verified evidence yet…"),
  never a large blank one.
- **Error state** (`matSafe`) — a section whose builder throws collapses to
  one honest line ("This part isn't available right now. The rest of your
  Discover space is still intact.") and every other section still renders.
- **Skeletons** (`.dx-skel`, `.dx-skel-line`) — shaped like the component
  they become; the shimmer respects `prefers-reduced-motion`.
- **Closing area** (`.dx-mat-close`) — the page ends with a rule, one line
  ("There's more to uncover."), and the ways forward side by side; the old
  dead zone between the last card and the CTAs is gone. The operator
  explore probe and the surfaces it paints live inside it.

## Rules the layer must keep

1. It may set component type, emphasis, span, collapsed/expanded and
   loading/empty/error state — from content already present (counts,
   `usable`, availability). It may **not** invent importance scores,
   reorder intelligence, or duplicate backend logic.
2. Evidence stays visually distinct from interpretation (provenance rows,
   the source lines) — never blended into narrative paragraphs.
3. "Not enough evidence" is designed, not hidden: small, dashed, with the
   honest sentence. It must never occupy the space of a full result.
4. No hover-only information; all expanders are buttons or keyboard-
   reachable; entry animations are opacity/transform only.

## Fixtures

`apps/web/ui-fixtures.html` drives the **real renderer** (stubbed fetch,
same `UnbifyDiscover.open` path) through the extreme cases: 2 short cards ·
10 cards · one extremely long card · empty market evidence · 12 unknowns ·
one recommendation only · multiple evidence sources · mixed confidence ·
a broken section. Resize the window for the mobile/tablet/desktop checks.
Open it from the static server (`/ui-fixtures.html`); it never talks to a
real API.
