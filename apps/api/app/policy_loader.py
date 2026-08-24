"""The registry → production bridge. Before this module existed, the model
registry was documentation: promote_model.py flipped states nothing read.

Rules:
- ACTIVE policy = the NEWEST registry row (family="policy") in state
  "production" carrying a loadable artifact. Anything else — no such row, a
  malformed artifact, an incompatible feature contract, any exception at all
  — resolves to the deterministic baseline (RuleBasedExperiencePolicy). The
  baseline is always available; an artifact can degrade the system to
  baseline, never below it.
- ROLLBACK is registry-state arithmetic, not a deploy: retire the newest
  production row and the loader's next refresh returns the previous
  production row — or the baseline if none remains.
- SHADOW = the newest row in state "shadow": its choice is computed on the
  same context and logged to shadow_predictions for offline comparison, but
  the user always gets the active policy's decision.
- The cache refreshes every CACHE_TTL_SECONDS per process, so promotion and
  rollback land without a restart.
"""
from __future__ import annotations

import time

from sqlalchemy.orm import Session

from .models import ModelRegistryEntry, ShadowPrediction
from .policy import RuleBasedExperiencePolicy
from .policy_bandit import IncompatibleArtifact, ServingBanditPolicy

CACHE_TTL_SECONDS = 60

_cache: dict = {"at": 0.0, "active": None, "active_id": None,
                "shadow": None, "shadow_id": None}


def _newest(db: Session, state: str) -> ModelRegistryEntry | None:
    return (db.query(ModelRegistryEntry)
            .filter_by(family="policy", state=state)
            .order_by(ModelRegistryEntry.created_at.desc()).first())


def _build(entry: ModelRegistryEntry | None):
    if entry is None or not entry.artifact:
        return None
    return ServingBanditPolicy(entry.artifact, f"{entry.name}:{entry.version}")


def refresh(db: Session, force: bool = False) -> None:
    now = time.time()
    if not force and now - _cache["at"] < CACHE_TTL_SECONDS:
        return
    _cache["at"] = now
    try:
        prod = _newest(db, "production")
        _cache["active"] = _build(prod)
        _cache["active_id"] = prod.id if prod else None
    except (IncompatibleArtifact, Exception):
        # a bad artifact must never take the journey down — baseline stands in
        _cache["active"] = None
        _cache["active_id"] = None
    try:
        sh = _newest(db, "shadow")
        _cache["shadow"] = _build(sh)
        _cache["shadow_id"] = sh.id if sh else None
    except (IncompatibleArtifact, Exception):
        _cache["shadow"] = None
        _cache["shadow_id"] = None


def active(db: Session):
    """The policy the live decision engine uses right now."""
    refresh(db)
    return _cache["active"] or RuleBasedExperiencePolicy()


def record_shadow(db: Session, session_id: str, context: dict,
                  eligible: list[str], production_action: str) -> None:
    """Run the shadow candidate on the identical decision point and log the
    disagreement surface — the evidence a canary decision is made from."""
    refresh(db)
    shadow = _cache["shadow"]
    if shadow is None or not eligible:
        return
    try:
        action, propensity, _ = shadow.choose_action(context, eligible)
    except Exception:
        return
    db.add(ShadowPrediction(
        model_id=_cache["shadow_id"], session_id=session_id,
        subject="policy_action",
        production_value={"action": production_action},
        shadow_value={"action": action, "propensity": propensity,
                      "agrees": action == production_action}))
    db.flush()
