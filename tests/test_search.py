import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from splitrestore.plan import BACKED_UP
from splitrestore.search.methods import METHODS, ai_guided, exhaustive, guided, random_search
from splitrestore.search.space import Evaluator, Space
from splitrestore.traffic import simulate

M = 60_000


@pytest.fixture(scope="module")
def small():
    return Space(simulate(1, "small"))


def test_exhaustive_finds_the_known_worst_plan(hand_log):
    """Known by hand: files before the upload, orders after completion but before the unsafe mark, sensors after it.
    No prescription (4) + no invoice (3) + overheated box marked safe (5) = 12."""
    r = exhaustive(Space(hand_log, 0, 15 * M, 15 * M), "torn")
    assert r.score == 12
    assert r.plan.files < 1 * M and 8 * M <= r.plan.orders < 14 * M and r.plan.sensors >= 14 * M


def test_window_limits_the_gap(hand_log):
    sp = Space(hand_log, 0, 15 * M, 4 * M)
    plans = [sp.plan(v) for v in sp.vectors()]
    assert plans and max(p.gap_ms for p in plans) <= 4 * M
    assert len(plans) < len(list(Space(hand_log, 0, 15 * M, 15 * M).vectors()))


def test_no_reachable_result_is_missed_by_the_window(hand_log):
    """Every plan on a fine time grid gives a result that the search space also contains."""
    sp = Space(hand_log, 0, 15 * M, 4 * M)
    ev = Evaluator(sp, "torn")
    known = {tuple(sp.plan(v).cuts(hand_log).values()) for v in sp.vectors()}
    index = lambda s, t: max(b for b in sp.starts[s] if b <= t)
    from splitrestore.plan import BackupPlan
    for o in range(0, 31):
        for f in range(max(0, o - 8), min(30, o + 8) + 1):
            for s in range(max(0, o - 8, f - 8), min(30, o + 8, f + 8) + 1):
                t = dict(zip(BACKED_UP, (o * M // 2, f * M // 2, s * M // 2)))
                own = {k: hand_log.own_index(k, hand_log.cut(v)) for k, v in t.items()}
                assert any(all(hand_log.own_index(k, c) == own[k] for k, c in zip(BACKED_UP, cut)) for cut in known)


@pytest.mark.parametrize("name", ["random", "guided", "ai"])
@pytest.mark.parametrize("objective", ["torn", "total"])
def test_methods_respect_budget_and_repeat(small, name, objective):
    f = METHODS[name]
    a, b = f(small, objective, budget=60, seed=4), f(small, objective, budget=60, seed=4)
    assert a.evaluations <= 60 and len(a.history) == a.evaluations
    assert a.history == sorted(a.history) and a.history == b.history and a.plan == b.plan
    assert a.plan.gap_ms <= small.window


def test_methods_stop_when_the_space_is_small(hand_log):
    sp = Space(hand_log, 7 * M, 9 * M, 1 * M)
    for f in (random_search, guided, ai_guided):
        assert f(sp, "torn", budget=10_000).evaluations <= len(list(sp.vectors()))


@settings(max_examples=12, deadline=None)
@given(st.integers(0, 5000), st.sampled_from(["torn", "total"]))
def test_no_method_ever_beats_exhaustive(seed, objective):
    sp = Space(simulate(seed, "small"), window_ms=60_000)
    best = exhaustive(sp, objective).score
    for f in (random_search, guided, ai_guided):
        assert f(sp, objective, budget=80, seed=seed).score <= best


def test_guided_with_a_large_budget_reaches_the_best(small):
    assert guided(small, "torn", budget=5000, seed=0).score == exhaustive(small, "torn").score
