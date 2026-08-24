"""LinUCB contextual bandit — the Phase-2 ExperiencePolicy implementation.

INACTIVE by default: it trains offline from propensity-logged decisions and
must pass offline evaluation (ml/evaluation/policy_evaluation.py) and shadow
review before ever being promoted. It only chooses among eligible safe actions.

Two properties matter for the pipeline around it:
- choose_action is ε-stochastic and returns the TRUE propensity of the chosen
  action — a deterministic argmax logs propensity 1.0 everywhere, and such a
  log can never support off-policy evaluation of the next policy.
- A⁻¹ is maintained incrementally (Sherman–Morrison rank-1 update), so a
  choose/update cycle costs O(d²) instead of an O(d³) inversion per action."""
from __future__ import annotations

import json
import random
from pathlib import Path

import numpy as np


class LinUCBPolicy:
    version = "linucb_v2"

    def __init__(self, n_features: int, alpha: float = 0.8,
                 exploration: float = 0.05, rng: random.Random | None = None):
        self.alpha = alpha
        self.exploration = exploration
        self.rng = rng or random.Random()
        self.n = n_features
        self.A_inv: dict[str, np.ndarray] = {}
        self.b: dict[str, np.ndarray] = {}

    def _ensure(self, action: str) -> None:
        if action not in self.A_inv:
            self.A_inv[action] = np.eye(self.n)
            self.b[action] = np.zeros(self.n)

    def ucb_scores(self, context_vec: np.ndarray,
                   eligible_actions: list[str]) -> dict[str, float]:
        scores = {}
        for a in eligible_actions:
            self._ensure(a)
            A_inv = self.A_inv[a]
            theta = A_inv @ self.b[a]
            scores[a] = float(theta @ context_vec
                              + self.alpha * np.sqrt(context_vec @ A_inv @ context_vec))
        return scores

    def choose_action(self, context_vec: np.ndarray,
                      eligible_actions: list[str]) -> tuple[str, float, dict]:
        """(action, true propensity, per-action UCB scores)."""
        scores = self.ucb_scores(context_vec, eligible_actions)
        greedy = max(scores, key=scores.get)
        k = len(eligible_actions)
        eps = self.exploration if k > 1 else 0.0
        if eps and self.rng.random() < eps:
            chosen = eligible_actions[self.rng.randrange(k)]
        else:
            chosen = greedy
        propensity = (1 - eps) + eps / k if chosen == greedy else eps / k
        return chosen, round(propensity, 6), scores

    def update(self, context_vec: np.ndarray, action: str, reward: float) -> None:
        self._ensure(action)
        A_inv = self.A_inv[action]
        # Sherman–Morrison: (A + xxᵀ)⁻¹ = A⁻¹ − (A⁻¹x xᵀA⁻¹)/(1 + xᵀA⁻¹x)
        Ax = A_inv @ context_vec
        self.A_inv[action] = A_inv - np.outer(Ax, Ax) / (1.0 + context_vec @ Ax)
        self.b[action] += reward * context_vec

    def save(self, path: str | Path) -> None:
        Path(path).write_text(json.dumps({
            "version": self.version, "alpha": self.alpha,
            "exploration": self.exploration, "n": self.n,
            "A_inv": {k: v.tolist() for k, v in self.A_inv.items()},
            "b": {k: v.tolist() for k, v in self.b.items()},
        }))

    @classmethod
    def load(cls, path: str | Path) -> "LinUCBPolicy":
        data = json.loads(Path(path).read_text())
        p = cls(data["n"], data["alpha"], data.get("exploration", 0.05))
        p.A_inv = {k: np.array(v) for k, v in data["A_inv"].items()}
        p.b = {k: np.array(v) for k, v in data["b"].items()}
        return p
