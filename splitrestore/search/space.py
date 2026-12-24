"""The set of backup plans worth testing, and the shared evaluator that counts every test."""
import itertools

from ..config import settings
from ..fast_engine import FastEngine
from ..plan import BACKED_UP, BackupPlan

OBJECTIVES = ("total", "torn")


def slot(log):
    """The backup slot of a run: (first, last) possible backup time."""
    s, end = settings()["search"], log.meta["traffic_end"]
    lo = int(end * s["slot_start"])
    return lo, min(end, lo + int(s["slot_minutes"] * 60_000))


class Space:
    """A plan is one position per store, where position i means "after this store's i-th write in the slot".

    Damage only changes when a store is written, so every other time gives the same result as one of these.
    The window limits the distance between the first and the last backup.
    """

    def __init__(self, log, lo=None, hi=None, window_ms=None):
        a, b = slot(log)
        self.log, self.lo, self.hi = log, a if lo is None else lo, b if hi is None else hi
        self.window = int(settings()["search"]["window_minutes"] * 60_000) if window_ms is None else window_ms
        self.starts = {s: log.boundaries(s, self.lo, self.hi) for s in BACKED_UP}
        self.sizes = tuple(len(self.starts[s]) for s in BACKED_UP)

    def plan(self, vec) -> BackupPlan | None:
        """Concrete backup times for these positions, or None if they do not fit into the window."""
        starts = [self.starts[s][i] for s, i in zip(BACKED_UP, vec)]
        last = max(starts)
        times = []
        for s, i, t in zip(BACKED_UP, vec, starts):
            t = max(t, last - self.window)
            if i + 1 < len(self.starts[s]) and t >= self.starts[s][i + 1]:
                return None
            times.append(t)
        return BackupPlan(*times)

    def random_vector(self, rng):
        """Pick a random moment, then a random position for each store near it."""
        while True:
            t0 = rng.uniform(self.lo, self.hi)
            vec = []
            for s in BACKED_UP:
                t = min(self.hi, rng.uniform(t0, t0 + self.window))
                b = self.starts[s]
                vec.append(max(i for i in range(len(b)) if b[i] <= t))
            if self.plan(vec):
                return tuple(vec)

    def vectors(self):
        return (v for v in itertools.product(*(range(n) for n in self.sizes)) if self.plan(v))


class BudgetSpent(Exception):
    pass


class Evaluator:
    """Runs plans through the fast engine. Testing the same plan again is free for every method."""

    def __init__(self, space, objective="total", budget=None, engine=None):
        if objective not in OBJECTIVES:
            raise ValueError(f"Unknown objective {objective!r}")
        self.space, self.objective, self.budget = space, objective, budget
        self.engine = engine or FastEngine(space.log)
        self.seen, self.history = {}, []
        self.best, self.best_vec = -1, None

    def __call__(self, vec):
        if vec in self.seen:
            return self.seen[vec]
        if self.budget is not None and len(self.seen) >= self.budget:
            raise BudgetSpent
        d = self.engine.evaluate(self.space.plan(vec)).damage
        score = d.total if self.objective == "total" else d.scores["torn"]
        self.seen[vec] = score
        if score > self.best:
            self.best, self.best_vec = score, vec
        self.history.append(self.best)
        return score
