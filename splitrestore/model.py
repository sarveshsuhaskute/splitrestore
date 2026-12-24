"""Risk model: predicts the damage of a backup plan without rebuilding any store.

It is trained only on this project's own simulated runs. Training and test runs use different seeds.
"""
import json
import random
from functools import lru_cache

import joblib
import numpy as np
from sklearn.ensemble import HistGradientBoostingRegressor

from .config import ROOT
from .damage import CATEGORIES
from .fast_engine import FastEngine
from .traffic import simulate

PATH = ROOT / "build" / "risk_model.joblib"
TRAIN_SEEDS = range(10_000, 10_060)
TEST_SEEDS = range(20_000, 20_020)

KINDS = ("prescription uploaded", "payment succeeded", "order created", "box assigned", "invoice created",
         "order completed", "temperature reading saved", "hot reading", "overheating alert saved",
         "box marked unsafe", "message queued", "message finished")
# Pairs (a, b, kind): writes of this kind that fall between backup a and backup b, with a sign for the direction
GAPS = [("files", "orders", "prescription uploaded"), ("files", "orders", "invoice created"),
        ("files", "orders", "order completed"), ("files", "orders", "order created"),
        ("orders", "sensors", "box marked unsafe"), ("orders", "sensors", "overheating alert saved"),
        ("orders", "sensors", "box assigned"), ("orders", "sensors", "hot reading")]
FEATURES = (["orders-files gap (s)", "orders-sensors gap (s)", "files-sensors gap (s)", "largest gap (s)"]
            + [f"{s} backup age (s)" for s in ("orders", "files", "sensors")]
            + [f"{k} between {a} and {b} backup" for a, b, k in GAPS]
            + [f"{k} after {s} backup" for s, k in (("orders", "payment succeeded"), ("orders", "box marked unsafe"),
                                                     ("files", "prescription uploaded"), ("files", "invoice created"),
                                                     ("sensors", "temperature reading saved"),
                                                     ("sensors", "overheating alert saved"))]
            + ["messages waiting at orders backup", "messages waiting at sensors backup"])


def _counts(log):
    """Running totals of every kind of write. Cached on the log."""
    c = getattr(log, "_kind_counts", None)
    if c is None or c.shape[1] != len(log) + 1:
        c = np.zeros((len(KINDS), len(log) + 1), dtype=np.int32)
        pos = {k: i for i, k in enumerate(KINDS)}
        for e in log.events:
            i = pos.get(e.event)
            if i is not None:
                c[i, e.seq] += 1
            if e.event == "temperature reading saved" and e.value["temp_dc"] > 80:
                c[pos["hot reading"], e.seq] += 1
        c = np.cumsum(c, axis=1)
        log._kind_counts, log._times_array = c, np.array(log._times)
    return c


def features(log, plans) -> np.ndarray:
    c, pos = _counts(log), {k: i for i, k in enumerate(KINDS)}
    t = {s: np.array([p.effective(getattr(p, s)) for p in plans], dtype=float) for s in ("orders", "files", "sensors")}
    times = log._times_array
    cut = {s: np.searchsorted(times, t[s], side="right") for s in t}
    n = len(log)
    at = lambda kind, s: c[pos[kind]][cut[s]]
    cols = [(t["orders"] - t["files"]) / 1000, (t["orders"] - t["sensors"]) / 1000, (t["files"] - t["sensors"]) / 1000]
    cols.append(np.max(np.abs(cols), axis=0))
    cols += [(log.end - t[s]) / 1000 for s in ("orders", "files", "sensors")]
    cols += [at(k, b) - at(k, a) for a, b, k in GAPS]
    cols += [c[pos[k]][n] - at(k, s) for s, k in (("orders", "payment succeeded"), ("orders", "box marked unsafe"),
                                                   ("files", "prescription uploaded"), ("files", "invoice created"),
                                                   ("sensors", "temperature reading saved"),
                                                   ("sensors", "overheating alert saved"))]
    cols += [at("message queued", s) - at("message finished", s) for s in ("orders", "sensors")]
    return np.column_stack(cols)


class RiskModel:
    def __init__(self):
        self.parts = {c: HistGradientBoostingRegressor(max_iter=150, learning_rate=0.1, max_leaf_nodes=15,
                                                       random_state=0) for c in CATEGORIES}

    def fit(self, X, Y):
        for i, c in enumerate(CATEGORIES):
            self.parts[c].fit(X, Y[:, i])
        return self

    def predict(self, X):
        return {c: np.maximum(0, m.predict(X)) for c, m in self.parts.items()}

    def predict_plans(self, log, plans, objective="total"):
        X = features(log, plans)
        if objective == "torn":
            return np.maximum(0, self.parts["torn"].predict(X))
        return sum(self.predict(X).values())


def samples(seed, profile, n):
    """Random plans for one run with their true damage from the fast engine."""
    from .search.space import Space
    log = simulate(seed, profile)
    space, fe, rng = Space(log), FastEngine(log), random.Random(f"samples:{seed}:{profile}")
    plans = [space.plan(space.random_vector(rng)) for _ in range(n)]
    Y = np.array([[fe.evaluate(p).damage.scores[c] for c in CATEGORIES] for p in plans], dtype=float)
    return features(log, plans), Y


def dataset(seeds, per_seed=80, profiles=("small", "low", "normal")):
    parts = [(s, *samples(s, profiles[s % len(profiles)], per_seed)) for s in seeds]
    X, Y = np.vstack([p[1] for p in parts]), np.vstack([p[2] for p in parts])
    return X, Y, np.concatenate([[p[0]] * len(p[1]) for p in parts])


def rank_correlation(a, b):
    r = lambda x: np.argsort(np.argsort(x)).astype(float)
    a, b = r(a), r(b)
    return float(np.corrcoef(a, b)[0, 1]) if a.std() and b.std() else 0.0


def train(save=True):
    X, Y, groups = dataset(TRAIN_SEEDS)
    Xt, Yt, gt = dataset(TEST_SEEDS)
    assert not set(groups) & set(gt), "a run appears in both training and test data"
    model = RiskModel().fit(X, Y)
    p = model.predict(Xt)
    total, truth = sum(p.values()), Yt.sum(axis=1)
    r2 = lambda y, q: float(1 - ((y - q) ** 2).sum() / ((y - y.mean()) ** 2).sum())
    per_run = {name: float(np.median([rank_correlation(y[gt == g], q[gt == g]) for g in np.unique(gt)]))
               for name, y, q in (("total", truth, total), ("torn", Yt[:, 0], p["torn"]))}
    metrics = {"train_runs": len(np.unique(groups)), "test_runs": len(np.unique(gt)), "train_plans": len(X),
               "test_plans": len(Xt), "r2_total": r2(truth, total), "r2_torn": r2(Yt[:, 0], p["torn"]),
               "mean_absolute_error_total": float(np.abs(truth - total).mean()),
               "median_damage_total": float(np.median(truth)),
               "median_rank_correlation_within_run_total": per_run["total"],
               "median_rank_correlation_within_run_torn": per_run["torn"],
               "train_seeds": [min(TRAIN_SEEDS), max(TRAIN_SEEDS)], "test_seeds": [min(TEST_SEEDS), max(TEST_SEEDS)]}
    if save:
        PATH.parent.mkdir(exist_ok=True)
        joblib.dump(model, PATH, compress=3)
        PATH.with_suffix(".json").write_text(json.dumps(metrics, indent=2) + "\n")
        load_model.cache_clear()
    return model, metrics


@lru_cache
def load_model() -> RiskModel:
    if not PATH.exists():
        raise FileNotFoundError("The risk model is not trained yet: run `make model`")
    return joblib.load(PATH)
