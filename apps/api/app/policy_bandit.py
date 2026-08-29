"""ServingBanditPolicy: a promoted LinUCB artifact, live in production.

The artifact is trained OFFLINE (ml/training) from propensity-logged
decisions, gated by doubly-robust evaluation, and promoted through the model
registry. This class only EXECUTES it: deterministic scoring from the stored
A⁻¹/b matrices, ε-greedy exploration with the TRUE propensity logged, and
hard guardrails — it chooses exclusively among the already-safety-gated
eligible actions, its exploration is capped, and any incompatibility raises
so the loader falls back to the deterministic baseline.

Feature contract: the artifact carries its own `feature_keys` — the numeric
context keys it was trained on (the same representation the offline DR
evaluator uses). Identical context + artifact ⇒ identical scores."""
from __future__ import annotations

import random

import numpy as np

from .config import settings

MAX_EXPLORATION = 0.15        # guardrail: a promoted artifact never explores wilder


class IncompatibleArtifact(Exception):
    pass


class ServingBanditPolicy:
    def __init__(self, artifact: dict, version: str,
                 feature_version: str = "ctx_numeric_v1",
                 rng: random.Random | None = None):
        self.feature_version = feature_version
        if (artifact or {}).get("algorithm") != "linucb":
            raise IncompatibleArtifact("unknown algorithm")
        keys = artifact.get("feature_keys")
        if not isinstance(keys, list) or not keys:
            raise IncompatibleArtifact("artifact carries no feature_keys")
        self.keys = [str(k) for k in keys]
        self.alpha = float(artifact.get("alpha") or 0.8)
        d = len(self.keys) + 1              # bias term
        try:
            self.A_inv = {a: np.array(m, dtype=float)
                          for a, m in (artifact.get("A_inv") or {}).items()}
            self.b = {a: np.array(v, dtype=float)
                      for a, v in (artifact.get("b") or {}).items()}
        except (TypeError, ValueError) as e:
            raise IncompatibleArtifact(f"malformed matrices: {e}")
        for a, m in self.A_inv.items():
            if m.shape != (d, d) or self.b.get(a) is None or self.b[a].shape != (d,):
                raise IncompatibleArtifact(f"matrix shape mismatch for action {a}")
        eps = float(artifact.get("exploration") or 0.05)
        if settings.app_env == "test":
            eps = 0.0                        # exploration is a production behavior
        self.exploration = min(MAX_EXPLORATION, max(0.0, eps))
        self.version = version
        self.rng = rng or random.Random()

    def _vector(self, context: dict) -> np.ndarray:
        vals = [1.0]
        for k in self.keys:
            v = (context or {}).get(k)
            if isinstance(v, bool):
                vals.append(1.0 if v else 0.0)
            elif isinstance(v, (int, float)):
                vals.append(float(v))
            else:
                vals.append(0.0)
        return np.array(vals)

    def choose_action(self, context: dict, eligible_actions: list[str]) -> tuple[str, float, dict]:
        x = self._vector(context)
        scores = {}
        for a in eligible_actions:
            A_inv, b = self.A_inv.get(a), self.b.get(a)
            if A_inv is None:
                scores[a] = 0.0             # unseen action: no belief, no bonus
                continue
            theta = A_inv @ b
            scores[a] = float(theta @ x + self.alpha * np.sqrt(x @ A_inv @ x))
        greedy = max(scores, key=scores.get)
        k = len(eligible_actions)
        eps = self.exploration if k > 1 else 0.0
        if eps and self.rng.random() < eps:
            chosen = eligible_actions[self.rng.randrange(k)]
        else:
            chosen = greedy
        propensity = (1 - eps) + eps / k if chosen == greedy else eps / k
        return chosen, round(propensity, 4), {a: round(s, 4) for a, s in scores.items()}
