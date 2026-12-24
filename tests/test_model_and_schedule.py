import numpy as np
import pytest

from splitrestore import model
from splitrestore.plan import BackupPlan
from splitrestore.schedule import Bench, Schedule, baselines, recommend
from splitrestore.traffic import simulate


def test_training_and_test_seeds_never_overlap():
    assert not set(model.TRAIN_SEEDS) & set(model.TEST_SEEDS)
    from experiments.common import SEEDS
    assert max(max(s) for s in SEEDS.values()) < min(model.TRAIN_SEEDS)


def test_features_do_not_use_the_answer(monkeypatch):
    """Predicting must not run the engine."""
    log = simulate(1, "small")
    monkeypatch.setattr("splitrestore.fast_engine.FastEngine.evaluate", lambda *a, **k: pytest.fail("engine used"))
    X = model.features(log, [BackupPlan(1, 2, 3), BackupPlan.aligned(log.end)])
    assert X.shape == (2, len(model.FEATURES)) and np.isfinite(X).all()
    # when everything is backed up at the end, nothing lies in any gap
    assert X[1, :4].tolist() == [0, 0, 0, 0] and X[1, 7:21].sum() == 0


def test_model_predicts_unseen_runs_better_than_the_mean():
    m = model.load_model()
    X, Y, groups = model.dataset(range(30_000, 30_006), per_seed=40)
    assert not set(groups) & set(model.TRAIN_SEEDS)
    total = sum(m.predict(X).values())
    truth = Y.sum(axis=1)
    assert ((truth - total) ** 2).sum() < 0.1 * ((truth - truth.mean()) ** 2).sum()


def test_schedule_turns_into_a_plan():
    s = Schedule(("sensors", "orders", "files"), step_s=60, pause_s=90, queue=True)
    p = s.plan(1_000_000)
    assert (p.sensors, p.orders, p.files, p.queue) == (1_000_000, 1_060_000, 1_120_000, 1_060_000)
    assert p.pause_ms == 90_000


def test_pause_that_covers_all_backups_removes_torn_damage():
    b = Bench(range(3), "normal", 2)
    assert b.summary(Schedule(step_s=60, pause_s=121))["torn_mean"] == 0
    assert b.summary(Schedule(step_s=60, pause_s=0))["torn_mean"] > 0
    assert b.summary(Schedule(step_s=60, pause_s=121))["delayed_writes_mean"] > 0


def test_recommendation_beats_every_baseline_on_its_own_runs_and_respects_the_pause_limit():
    b = Bench(range(3), "small", 2)
    pick, table = recommend(b, max_pause_s=30)
    assert pick.pause_s <= 30
    got = b.summary(pick)["broken_mean"]
    assert all(got <= b.summary(s)["broken_mean"] + 0.05 for s in baselines().values())
    assert table[0]["broken_mean"] <= got + 1e-9


def test_a_rebuilt_order_without_prescription_still_counts():
    """The repair step must not look better than it is: its rebuilt orders can lack a prescription."""
    b = Bench(range(4), "normal", 2)
    r = b.summary(Schedule(("orders", "files", "sensors"), 60, 0, repair=True))
    assert r["torn_mean"] == r["external_mean"] == r["unfinished_mean"] == 0
    assert r["no_prescription_count_mean"] > 0
    assert r["broken_mean"] >= 4 * r["no_prescription_count_mean"] - 1e-9
