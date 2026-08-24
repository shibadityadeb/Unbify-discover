"""Offline policy evaluation from propensity-logged decisions.

The gate a candidate policy must pass before shadow deployment is the
DOUBLY-ROBUST estimator: a per-action ridge reward model (direct method)
corrected by inverse-propensity-weighted residuals on the rows where the
candidate agrees with the log. Plain IPS is kept for comparison, but on a
log with little exploration IPS alone is high-variance and match-starved —
DR stays consistent if EITHER the reward model or the propensities are right.

Propensities come from the logging policy itself (rule_v1_eps and later log
true ε-greedy propensities). Rows logged by the old deterministic policy
(propensity 1.0 everywhere) cannot identify counterfactuals; they still feed
the reward model but carry no correction weight beyond their own action."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

REWARD_WEIGHTS = {"completed": 0.4, "calibration": 0.6}  # reward_v1 composite
MIN_PROPENSITY = 0.01   # variance guard: weights are capped at 1/MIN_PROPENSITY


def composite_reward(components: dict) -> float:
    return sum(REWARD_WEIGHTS.get(k, 0.0) * v for k, v in (components or {}).items()
               if isinstance(v, (int, float)))


def load_rows(dataset_path: str | Path) -> list[dict]:
    rows = []
    for line in Path(dataset_path).read_text().splitlines():
        row = json.loads(line)
        if "_meta" in row:
            continue
        rows.append(row)
    return rows


def numeric_context_keys(rows: list[dict]) -> list[str]:
    """The feature space is whatever numeric/boolean signals the log actually
    contains — discovered from the data, never a maintained field list."""
    keys = set()
    for r in rows:
        for k, v in (r.get("context") or {}).items():
            if isinstance(v, (bool, int, float)):
                keys.add(k)
    return sorted(keys)


def context_vector(context: dict, keys: list[str]) -> np.ndarray:
    vals = [1.0]                                   # bias term
    for k in keys:
        v = (context or {}).get(k)
        if isinstance(v, bool):
            vals.append(1.0 if v else 0.0)
        elif isinstance(v, (int, float)):
            vals.append(float(v))
        else:
            vals.append(0.0)
    return np.array(vals)


def fit_direct_model(rows: list[dict], keys: list[str],
                     ridge_lambda: float = 1.0) -> dict:
    """Per-action ridge regression context → reward. Actions with no
    observations fall back to the global mean reward."""
    by_action: dict[str, list[tuple[np.ndarray, float]]] = {}
    all_rewards = []
    for r in rows:
        x = context_vector(r.get("context"), keys)
        y = composite_reward(r.get("reward_components"))
        by_action.setdefault(r["action"], []).append((x, y))
        all_rewards.append(y)
    thetas = {}
    d = len(keys) + 1
    for action, pairs in by_action.items():
        X = np.stack([p[0] for p in pairs])
        y = np.array([p[1] for p in pairs])
        thetas[action] = np.linalg.solve(X.T @ X + ridge_lambda * np.eye(d), X.T @ y)
    mean_reward = float(np.mean(all_rewards)) if all_rewards else 0.0
    return {"thetas": thetas, "mean_reward": mean_reward, "keys": keys}


def predict_reward(model: dict, context: dict, action: str) -> float:
    theta = model["thetas"].get(action)
    if theta is None:
        return model["mean_reward"]
    return float(theta @ context_vector(context, model["keys"]))


def ips_estimate(dataset_path: str | Path, candidate_choose) -> dict:
    """candidate_choose(context, eligible) -> action. Returns IPS value estimate."""
    total, matched, value = 0, 0, 0.0
    for row in load_rows(dataset_path):
        total += 1
        candidate_action = candidate_choose(row["context"], row["eligible"])
        p = max(float(row.get("propensity") or 0.0), MIN_PROPENSITY)
        if candidate_action == row["action"] and row.get("propensity", 0) > 0:
            matched += 1
            value += composite_reward(row["reward_components"]) / p
    return {"n": total, "matched": matched,
            "ips_value": value / total if total else 0.0,
            "match_rate": matched / total if total else 0.0}


def dr_estimate(dataset_path: str | Path, candidate_choose,
                ridge_lambda: float = 1.0) -> dict:
    """Doubly-robust value of the candidate policy on the logged data:
      V = mean_i [ Q̂(x_i, π(x_i)) + 1{π(x_i)=a_i}/p_i · (r_i − Q̂(x_i, a_i)) ]
    Consistent if either Q̂ or the logged propensities are correct."""
    rows = load_rows(dataset_path)
    if not rows:
        return {"n": 0, "dr_value": 0.0, "direct_value": 0.0,
                "match_rate": 0.0, "ips_value": 0.0}
    keys = numeric_context_keys(rows)
    model = fit_direct_model(rows, keys, ridge_lambda)
    total = matched = 0
    dr_sum = direct_sum = ips_sum = 0.0
    for row in rows:
        total += 1
        pi_action = candidate_choose(row["context"], row["eligible"])
        q_pi = predict_reward(model, row["context"], pi_action)
        direct_sum += q_pi
        correction = 0.0
        if pi_action == row["action"]:
            matched += 1
            p = max(float(row.get("propensity") or 0.0), MIN_PROPENSITY)
            r = composite_reward(row["reward_components"])
            q_logged = predict_reward(model, row["context"], row["action"])
            correction = (r - q_logged) / p
            ips_sum += r / p
        dr_sum += q_pi + correction
    return {"n": total, "matched": matched,
            "match_rate": matched / total,
            "dr_value": dr_sum / total,
            "direct_value": direct_sum / total,
            "ips_value": ips_sum / total,
            "feature_keys": keys}
