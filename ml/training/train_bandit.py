"""Fit a LinUCB policy candidate from a propensity-logged bandit dataset and
register it — as a CANDIDATE. Promotion to shadow/production is a separate,
explicit act (scripts/promote_model.py) gated on the doubly-robust numbers
this script records into the registry row.

    python ml/training/train_bandit.py ml/registry/datasets/bandit_v1_x.jsonl

The artifact schema matches app/policy_bandit.ServingBanditPolicy exactly:
feature_keys discovered from the logged contexts (the same representation
the offline DR evaluator uses), per-action A_inv/b, alpha, exploration."""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "apps" / "api"))

from evaluation import policy_evaluation as pe          # noqa: E402

POLICY_NAME = "journey_linucb"
ALGO_VERSION = "linucb_v2"
ALPHA = 0.8
EXPLORATION = 0.05


def fit(dataset_path: str | Path) -> dict:
    rows = pe.load_rows(dataset_path)
    if not rows:
        raise SystemExit("empty dataset — nothing to fit")
    keys = pe.numeric_context_keys(rows)
    d = len(keys) + 1
    A = {}
    b = {}
    for r in rows:
        x = pe.context_vector(r.get("context"), keys)
        a = r["action"]
        if a not in A:
            A[a] = np.eye(d)
            b[a] = np.zeros(d)
        A[a] += np.outer(x, x)
        b[a] += pe.composite_reward(r.get("reward_components")) * x
    artifact = {
        "algorithm": "linucb", "algo_version": ALGO_VERSION,
        "feature_keys": keys, "alpha": ALPHA, "exploration": EXPLORATION,
        "A_inv": {a: np.linalg.inv(m).tolist() for a, m in A.items()},
        "b": {a: v.tolist() for a, v in b.items()},
    }

    # self-evaluation on the log: the candidate's greedy choice, doubly-robust
    def choose(context, eligible):
        x = pe.context_vector(context, keys)
        best, best_v = None, -1e18
        for act in eligible:
            if act not in A:
                continue
            A_inv = np.linalg.inv(A[act])
            v = float((A_inv @ b[act]) @ x)
            if v > best_v:
                best, best_v = act, v
        return best or (eligible[0] if eligible else "")

    metrics = pe.dr_estimate(dataset_path, choose)
    # reference point: a policy matching nothing scores the dataset's mean
    # reward through the direct model — the floor a candidate must clear
    floor = pe.dr_estimate(dataset_path, lambda ctx, elig: "__no_action__")
    metrics["meanRewardFloor"] = floor["direct_value"]
    return {"artifact": artifact, "metrics": {k: v for k, v in metrics.items()
                                              if k != "feature_keys"},
            "feature_keys": keys, "rows": len(rows)}


def register(dataset_path: str | Path) -> str:
    from app.db import SessionLocal
    from app.models import ModelRegistryEntry
    out = fit(dataset_path)
    version = Path(dataset_path).stem
    with SessionLocal() as db:
        entry = ModelRegistryEntry(
            name=POLICY_NAME, family="policy", version=version,
            artifact_uri=f"registry:{POLICY_NAME}:{version}",
            feature_version="ctx_numeric_v1",
            dataset_ref=str(dataset_path), metrics=out["metrics"],
            state="candidate", artifact=out["artifact"])
        db.add(entry)
        db.commit()
        print(f"registered candidate {entry.id} · {POLICY_NAME} v{version} "
              f"· dr_value={out['metrics'].get('dr_value'):.3f} "
              f"· match_rate={out['metrics'].get('match_rate'):.2f} "
              f"· {out['rows']} rows")
        return entry.id


if __name__ == "__main__":
    register(sys.argv[1])
