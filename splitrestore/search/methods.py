"""Four ways to look for the backup timing that causes the worst damage."""
import random
from dataclasses import dataclass

from .space import BudgetSpent, Evaluator

STEPS = (1, -1, 2, -2, 5, -5, 12, -12)
MAX_IDLE = 2000  # stop when this many proposals in a row were already tested (tiny spaces)


@dataclass
class SearchResult:
    method: str
    plan: object
    score: float
    evaluations: int
    history: list  # best score after each evaluation


def _finish(name, ev):
    return SearchResult(name, ev.space.plan(ev.best_vec), ev.best, len(ev.seen), ev.history)


def _run(name, ev, loop):
    try:
        loop()
    except BudgetSpent:
        pass
    return _finish(name, ev)


def exhaustive(space, objective="total", budget=None, seed=0, engine=None):
    """Test every plan. Only possible on small logs, where it gives the correct answer."""
    ev = Evaluator(space, objective, None, engine)
    for v in space.vectors():
        ev(v)
    return _finish("exhaustive", ev)


def random_search(space, objective="total", budget=200, seed=0, engine=None):
    ev, rng = Evaluator(space, objective, budget, engine), random.Random(f"random:{seed}")

    def loop():
        idle = 0
        while idle < MAX_IDLE:
            before = len(ev.seen)
            ev(space.random_vector(rng))
            idle = 0 if len(ev.seen) > before else idle + 1
    return _run("random", ev, loop)


def neighbours(space, vec, rng):
    """Move one store, or move all stores together, by a few writes."""
    out = []
    for step in STEPS:
        for axis in range(3):
            v = list(vec)
            v[axis] += step
            out.append(v)
        out.append([x + step for x in vec])
    for axis in range(3):  # one longer jump per store
        v = list(vec)
        v[axis] = rng.randrange(space.sizes[axis])
        out.append(v)
    good = {tuple(v) for v in out if all(0 <= x < n for x, n in zip(v, space.sizes))}
    good = sorted(v for v in good if v != tuple(vec) and space.plan(v))
    rng.shuffle(good)
    return good


def climb(ev, start, rng, order=None):
    """Walk uphill until no neighbour is better."""
    here, score = start, ev(start)
    while True:
        options = neighbours(ev.space, here, rng)
        if order:
            options = order(options)
        for v in options:
            s = ev(v)
            if s > score:
                here, score = v, s
                break
        else:
            return


def guided(space, objective="total", budget=200, seed=0, engine=None):
    """Local search with restarts: take the best of a few random plans, climb, and start again."""
    ev, rng = Evaluator(space, objective, budget, engine), random.Random(f"guided:{seed}")

    def loop():
        idle = 0
        while idle < MAX_IDLE:
            before = len(ev.seen)
            climb(ev, max((space.random_vector(rng) for _ in range(6)), key=ev), rng)
            idle = 0 if len(ev.seen) > before else idle + 1
    return _run("guided", ev, loop)


def ai_guided(space, objective="total", budget=200, seed=0, engine=None, model=None, refine=True, pool=1000):
    """The risk model ranks many untested plans; the most risky ones are tested first.

    With `refine`, the climb starts from the best plan found that way and the model also decides which
    neighbour to test first. Without it, the budget is spent on the model's ranking alone.
    """
    from ..model import load_model
    model = model or load_model()
    ev, rng = Evaluator(space, objective, budget, engine), random.Random(f"ai:{seed}")

    def rank(vecs):
        if not vecs:
            return []
        p = model.predict_plans(space.log, [space.plan(v) for v in vecs], objective)
        return [v for _, v in sorted(zip(p, vecs), key=lambda x: -x[0])]

    def loop():
        idle = 0
        while idle < 20:
            before = len(ev.seen)
            ranked = rank(sorted({space.random_vector(rng) for _ in range(pool)}))
            top = ranked[: max(5, budget // 10)] if refine else ranked[:budget]
            best = max(top, key=ev)
            if refine:
                climb(ev, best, rng, rank)
            idle = 0 if len(ev.seen) > before else idle + 1
    return _run("ai" if refine else "ai_rank_only", ev, loop)


METHODS = {"exhaustive": exhaustive, "random": random_search, "guided": guided, "ai": ai_guided}
