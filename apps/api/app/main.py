"""UNBIFY Discover API — modular monolith. Serves /v1 + the experience layer."""
from __future__ import annotations

import logging
import re
import uuid

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from .api.v1 import router as v1_router
from .config import settings
from .db import Base, engine, SessionLocal
from .llm.gateway import available as llm_available
from .opportunities import seed_opportunities

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("unbify")

settings.validate_production()

app = FastAPI(title="UNBIFY Discover", version="1.0.0", docs_url="/api/docs")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.app_url] if settings.is_production else ["*"],
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["Content-Type"],
)


@app.middleware("http")
async def request_context(request: Request, call_next):
    request.state.request_id = uuid.uuid4().hex[:12]
    response = await call_next(request)
    response.headers["X-Request-Id"] = request.state.request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    # API responses carry one person's in-progress answers and there is no auth
    # yet to say whose they are. Nothing about them may be stored by a browser,
    # a proxy, or a back/forward cache — a resumed or re-shown payload would be
    # someone else's session on a shared machine.
    if request.url.path.startswith("/v1/"):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
    return response


@app.get("/health/live")
def live():
    return {"ok": True}


@app.get("/health/ready")
def ready():
    try:
        with SessionLocal() as db:
            db.execute(text("SELECT 1"))
    except Exception as e:  # pragma: no cover
        return {"ok": False, "db": str(e)}
    return {"ok": True, "db": True, "llm": llm_available(), "env": settings.app_env}


app.include_router(v1_router)

# dev convenience: schema + seeds (production uses Alembic migrations)
if not settings.is_production:
    Base.metadata.create_all(engine)
    # create_all never ALTERs: a users table from before accounts existed would
    # be missing the auth columns and every login would 500. Adding a column is
    # the one migration sqlite and postgres both do in place.
    from sqlalchemy import inspect as sa_inspect
    # dev-only column shim: create_all adds missing TABLES but never missing
    # COLUMNS on existing ones. Every column added by a migration to a
    # pre-existing table needs an entry here, or a dev database silently
    # drifts behind the models (bit us in the first production deploy —
    # model_registry.artifact and policy_decisions.feature_version were
    # missing from the shared DB).
    _shims = {
        "users": {"name": "VARCHAR(120)", "password_hash": "VARCHAR(256)",
                  "google_sub": "VARCHAR(64)", "last_login_at": "TIMESTAMP"},
        "market_postings": {"description": "TEXT"},
        "model_registry": {"artifact": "JSON"},           # 0015
        "policy_decisions": {"feature_version": "VARCHAR(40)"},  # 0016
    }
    _inspector = sa_inspect(engine)
    with engine.begin() as conn:
        for _table, _wanted in _shims.items():
            _existing = {c["name"] for c in _inspector.get_columns(_table)}
            for col, ddl in _wanted.items():
                if col not in _existing:
                    conn.execute(text(f"ALTER TABLE {_table} ADD COLUMN {col} {ddl}"))
    with SessionLocal() as db:
        n = seed_opportunities(db)
        from .figure_kb import seed_figures
        f = seed_figures(db)
        from .quotes import seed as seed_quotes
        from .world.ingestion import seed_ontology, seed_baseline_signals
        from .world.signals import recompute_signals
        seed_ontology(db)
        seed_quotes(db)
        seed_baseline_signals(db)
        recompute_signals(db)
        db.commit()
        if n or f:
            log.info("seeded %d opportunities, %d public figures", n, f)

class RevalidatingStatic(StaticFiles):
    """Static assets that must be re-checked before reuse.

    The default headers let a browser keep discover.js indefinitely, so a
    person testing the app kept running code that had already been replaced —
    the fix was invisible to them and every reported "bug" was actually an old
    build. ETags still make the common case a 304 with no body, so this costs a
    conditional request, not a download.
    """

    def is_not_modified(self, response_headers, request_headers) -> bool:
        return super().is_not_modified(response_headers, request_headers)

    async def get_response(self, path: str, scope):
        response = await super().get_response(path, scope)
        if path.endswith((".js", ".css", ".html")) or path in ("", "/"):
            response.headers["Cache-Control"] = "no-cache, must-revalidate"
        return response


ASSET_PATTERN = re.compile(r'(href|src)="((?:styles|discover|main)\.(?:css|js))"')


def _asset_version(name: str) -> str:
    """A short stamp that changes whenever the file does."""
    path = settings.web_dir / name
    try:
        return f"{int(path.stat().st_mtime)}"
    except OSError:
        return "0"


@app.get("/", include_in_schema=False)
@app.get("/index.html", include_in_schema=False)
def index():
    """Serve the shell with versioned asset URLs.

    Cache-Control alone could not rescue anyone who had already cached these
    files during a window when the server sent no cache headers at all: a
    browser applies heuristic freshness to a header-less response and will not
    revalidate until that expires, so the fix could never reach the person who
    most needed it. A changing query string makes the stale entry unreachable
    instead of merely stale.
    """
    html = (settings.web_dir / "index.html").read_text(encoding="utf-8")
    html = ASSET_PATTERN.sub(
        lambda m: f'{m.group(1)}="{m.group(2)}?v={_asset_version(m.group(2))}"', html)
    return Response(content=html, media_type="text/html",
                    headers={"Cache-Control": "no-store, must-revalidate"})


# the experience layer
app.mount("/", RevalidatingStatic(directory=str(settings.web_dir), html=True), name="web")
