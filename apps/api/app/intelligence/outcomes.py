"""Versioned outcome ontology + the recommendation→outcome chain (V3 §22-23).

Levels are epistemic, not equal rewards: engagement is not intent, intent is
not completion, completion is not a real-world result. The chain assembles
what ACTUALLY happened after recommendations from rows that already exist —
feedback, experiments, reported outcomes, events — so offline learning can
later associate person-state × opportunity × context with results without
any schema redesign. Nothing here infers an outcome; it only orders
recorded ones."""
from __future__ import annotations

from sqlalchemy.orm import Session

from ..models import DiscoverSession, DiscoveryFeedback, Event, ExperimentRun, Outcome

OUTCOME_ONTOLOGY_VERSION = "outcome_v1"

# level 1 engagement · 2 intent · 3 completion · 4 real-world · 5 reported value
LEVELS = {
    "recommendation_viewed": 1,
    "edge_viewed": 1,
    "share_created": 1,
    "would_explore:MAYBE": 2,
    "would_explore:DEFINITELY": 2,
    "experiment_started": 2,
    "direction_selected": 2,
    "experiment_completed": 3,
    "outcome_reported": 4,
    "feels_like_me:VERY_MUCH": 5,
    "feels_like_me:SOMEWHAT": 5,
    "feels_like_me:NOT_REALLY": 5,
    "feels_like_me:NOT_AT_ALL": 5,
    "would_explore:NOT_REALLY": 5,
    "would_explore:NO": 5,
}


def chain(db: Session, session: DiscoverSession) -> dict:
    """Everything recorded downstream of recommendations for this session,
    ordered in time, each entry leveled by the versioned ontology."""
    entries = []

    for f in (db.query(DiscoveryFeedback).filter_by(session_id=session.id).all()):
        key = ("would_explore:" + f.answer if f.subject_kind == "recommendation"
               else "feels_like_me:" + f.answer)
        entries.append({"at": f.created_at.isoformat() + "Z", "kind": key,
                        "level": LEVELS.get(key, 5), "subject": f.subject_key,
                        "source": "discovery_feedback"})

    for r in (db.query(ExperimentRun).filter_by(session_id=session.id).all()):
        entries.append({"at": r.started_at.isoformat() + "Z",
                        "kind": "experiment_started", "level": LEVELS["experiment_started"],
                        "subject": r.action[:80], "source": "experiment_run"})
        if r.status == "completed":
            entries.append({"at": (r.completed_at or r.started_at).isoformat() + "Z",
                            "kind": "experiment_completed",
                            "level": LEVELS["experiment_completed"],
                            "subject": r.action[:80],
                            "verdict": (r.outcome or {}).get("verdict"),
                            "source": "experiment_run"})

    for o in (db.query(Outcome).filter_by(session_id=session.id).all()):
        entries.append({"at": o.created_at.isoformat() + "Z",
                        "kind": "outcome_reported", "level": LEVELS["outcome_reported"],
                        "subject": o.kind, "source": "outcome"})

    for e in (db.query(Event).filter_by(session_id=session.id)
              .filter(Event.type.in_(("intelligence.recommendations",
                                      "intelligence.edge", "edge.share_created",
                                      "insights.direction"))).all()):
        kind = {"intelligence.recommendations": "recommendation_viewed",
                "intelligence.edge": "edge_viewed",
                "edge.share_created": "share_created",
                "insights.direction": "direction_selected"}[e.type]
        entries.append({"at": e.created_at.isoformat() + "Z", "kind": kind,
                        "level": LEVELS[kind], "subject": str((e.payload or {}))[:80],
                        "source": "event"})

    entries.sort(key=lambda x: x["at"])
    return {"version": OUTCOME_ONTOLOGY_VERSION, "entries": entries,
            "highestLevel": max((e["level"] for e in entries), default=0),
            "counts": {lvl: sum(1 for e in entries if e["level"] == lvl)
                       for lvl in range(1, 6)}}
