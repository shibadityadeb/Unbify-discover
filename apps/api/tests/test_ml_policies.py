"""The ML layer: LinUCB with true propensities and O(d²) updates, and the
doubly-robust offline evaluator that gates any policy before shadow review."""
import json
import random
import sys
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")

ML_DIR = Path(__file__).resolve().parents[3] / "ml"
sys.path.insert(0, str(ML_DIR))

from policies.linucb import LinUCBPolicy                    # noqa: E402
from evaluation import policy_evaluation as pe              # noqa: E402


def test_linucb_sherman_morrison_matches_full_inverse():
    """The incremental A⁻¹ must equal inverting A = I + Σ xxᵀ directly."""
    rng = np.random.default_rng(3)
    p = LinUCBPolicy(4, exploration=0.0)
    A = np.eye(4)
    for _ in range(25):
        x = rng.normal(size=4)
        p.update(x, "a", reward=float(rng.random()))
        A += np.outer(x, x)
    assert np.allclose(p.A_inv["a"], np.linalg.inv(A), atol=1e-8)


def test_linucb_propensities_are_true_probabilities():
    p = LinUCBPolicy(3, exploration=0.3, rng=random.Random(11))
    x = np.array([1.0, 0.5, -0.2])
    eligible = ["a", "b", "c"]
    greedy = max(p.ucb_scores(x, eligible), key=p.ucb_scores(x, eligible).get)
    seen = {}
    for _ in range(600):
        a, prop, _ = p.choose_action(x, eligible)
        expected = (1 - 0.3) + 0.3 / 3 if a == greedy else 0.3 / 3
        assert abs(prop - expected) < 1e-9
        seen[a] = seen.get(a, 0) + 1
    assert len(seen) > 1, "exploration must actually visit non-greedy actions"
    # single eligible action: certainty, propensity 1.0
    a, prop, _ = p.choose_action(x, ["only"])
    assert a == "only" and prop == 1.0


def test_linucb_save_load_roundtrip(tmp_path):
    p = LinUCBPolicy(3, exploration=0.1)
    p.update(np.array([1.0, 0.0, 1.0]), "a", 0.7)
    path = tmp_path / "policy.json"
    p.save(path)
    q = LinUCBPolicy.load(path)
    assert np.allclose(q.A_inv["a"], p.A_inv["a"])
    assert np.allclose(q.b["a"], p.b["a"])


def _write_dataset(path: Path, rows: list[dict]) -> Path:
    with path.open("w") as f:
        f.write(json.dumps({"_meta": {"dataset_version": "test"}}) + "\n")
        for r in rows:
            f.write(json.dumps(r) + "\n")
    return path


def test_dr_estimator_recovers_the_better_policy(tmp_path):
    """On a log where action 'good' pays and 'bad' doesn't, DR must value the
    always-good policy above the always-bad one — with propensity-logged
    exploration data, not oracle access."""
    rng = random.Random(5)
    rows = []
    for _ in range(300):
        ctx = {"evidence": rng.randint(0, 10), "fatigued": rng.random() < 0.3}
        eps, k = 0.2, 2
        greedy = "good"
        explore = rng.random() < eps
        action = (["good", "bad"][rng.randrange(k)]) if explore else greedy
        prop = (1 - eps) + eps / k if action == greedy else eps / k
        reward = 1.0 if action == "good" else 0.1
        rows.append({"context": ctx, "eligible": ["good", "bad"],
                     "action": action, "propensity": prop,
                     "reward_components": {"completed": reward, "calibration": reward}})
    ds = _write_dataset(tmp_path / "bandit.jsonl", rows)
    good = pe.dr_estimate(ds, lambda ctx, elig: "good")
    bad = pe.dr_estimate(ds, lambda ctx, elig: "bad")
    assert good["n"] == 300
    assert good["dr_value"] > bad["dr_value"]
    assert good["dr_value"] == pytest.approx(1.0, abs=0.15)
    assert bad["dr_value"] == pytest.approx(0.1, abs=0.15)
    # the direct model's feature space came from the data itself
    assert set(good["feature_keys"]) == {"evidence", "fatigued"}


def test_dr_survives_deterministic_legacy_rows(tmp_path):
    """Rows logged by the old propensity-1.0 policy must not blow up the
    estimator — they inform the reward model and correct only their own
    action."""
    rows = [{"context": {"evidence": i}, "eligible": ["a", "b"], "action": "a",
             "propensity": 1.0,
             "reward_components": {"completed": 0.5, "calibration": 0.5}}
            for i in range(40)]
    ds = _write_dataset(tmp_path / "legacy.jsonl", rows)
    est = pe.dr_estimate(ds, lambda ctx, elig: "a")
    assert est["match_rate"] == 1.0
    assert est["dr_value"] == pytest.approx(0.5, abs=0.05)
