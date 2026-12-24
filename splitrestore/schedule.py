"""Looks for a safer backup schedule: order of the backups, smaller gaps, a write pause, and a repair step.

A schedule is a recipe that can be started at any moment. Backups run one after another. `step_s` is the
time from the start of one backup to the start of the next.
"""
import itertools
import random
import statistics as st
from dataclasses import asdict, dataclass

from .config import settings
from .damage import CATEGORIES
from .fast_engine import FastEngine
from .plan import BACKED_UP, BackupPlan
from .search.space import slot
from .traffic import simulate


@dataclass(frozen=True)
class Schedule:
    order: tuple = ("orders", "files", "sensors")
    step_s: float = 60
    pause_s: float = 0
    repair: bool = False
    queue: bool = False  # also back up the queue, in the same step as the orders store

    def plan(self, start) -> BackupPlan:
        t = {s: int(start + i * self.step_s * 1000) for i, s in enumerate(self.order)}
        return BackupPlan(**t, queue=t["orders"] if self.queue else None, pause_ms=int(self.pause_s * 1000),
                          repair=self.repair)

    @property
    def name(self):
        parts = ["all at once" if self.step_s == 0 else " > ".join(self.order) + f", {self.step_s:g} s apart"]
        if self.pause_s:
            parts.append(f"{self.pause_s:g} s write pause")
        if self.queue:
            parts.append("queue backed up")
        if self.repair:
            parts.append("repair step")
        return ", ".join(parts)

    def to_dict(self):
        return {**asdict(self), "order": list(self.order), "name": self.name}


def baselines():
    d = settings()["schedule"]["store_backup_seconds"]
    return {
        "Alphabetical order": Schedule(("files", "orders", "sensors"), d),
        "Files first, orders last": Schedule(("files", "sensors", "orders"), d),
        "All at the same instant (ideal)": Schedule(step_s=0),
    }


def starts(log, seed, n):
    """Moments at which the backup round starts: random, because nobody knows the traffic in advance."""
    lo, hi = slot(log)
    longest = int(3 * settings()["schedule"]["store_backup_seconds"] * 1000)
    rng = random.Random(f"starts:{seed}")
    return [int(rng.uniform(lo, max(lo + 1, hi - longest))) for _ in range(n)]


class Bench:
    """Evaluates schedules on a fixed set of runs, so that every schedule faces the same traffic."""

    def __init__(self, seeds, profile="normal", starts_per_seed=3, cfg=None):
        self.runs = []
        for s in seeds:
            log = simulate(s, profile)
            self.runs.append((s, FastEngine(log, cfg), starts(log, s, starts_per_seed)))

    def rows(self, schedule):
        """One row per seed: mean over the start moments of that seed."""
        out = []
        for seed, fe, ts in self.runs:
            ds = [(fe.evaluate(schedule.plan(t)).damage, self.delayed(fe.log, schedule, t)) for t in ts]
            row = {"seed": seed, "total": st.mean(d.total for d, _ in ds), "count": st.mean(d.count for d, _ in ds),
                   "delayed_writes": st.mean(n for _, n in ds)}
            row["broken"] = st.mean(d.broken_score for d, _ in ds)
            row["broken_count"] = st.mean(len(d.broken_rules) for d, _ in ds)
            row["no_prescription_count"] = st.mean(d.by_rule().get("order_has_prescription", 0) for d, _ in ds)
            for c in CATEGORIES:
                row[c] = st.mean(d.scores[c] for d, _ in ds)
                row[f"{c}_count"] = st.mean(d.counts[c] for d, _ in ds)
            out.append(row)
        return out

    @staticmethod
    def delayed(log, schedule, t):
        """How many customer and sensor writes would have to wait during the pause."""
        return log.cut(t + schedule.pause_s * 1000) - log.cut(t) if schedule.pause_s else 0

    def summary(self, schedule):
        rows = self.rows(schedule)
        out = {**schedule.to_dict(), "seeds": len(rows)}
        for k in ("broken", "broken_count", "no_prescription_count", "total", "count", "delayed_writes", *CATEGORIES, *(f"{c}_count" for c in CATEGORIES)):
            v = [r[k] for r in rows]
            q = st.quantiles(v, n=4) if len(v) > 1 else [v[0]] * 3
            out[k], out[f"{k}_q1"], out[f"{k}_q3"] = st.median(v), q[0], q[2]
            out[f"{k}_mean"] = st.mean(v)
        return out


def candidates():
    s = settings()["schedule"]
    d = s["store_backup_seconds"]
    for order in itertools.permutations(BACKED_UP):
        for step in (d, d / 2, 5):
            for pause in s["pause_options_seconds"]:
                for repair, queue in itertools.product((False, True), repeat=2):
                    yield Schedule(order, step, pause, repair, queue)


def recommend(bench, max_pause_s=None):
    """Pick a schedule within the pause limit.

    The goal is the least damage from broken rules, whatever their category. Records that are simply gone are shown
    in the total but not used for the choice: they depend on how old the backup is, and only more frequent backups
    help. A rebuilt order without its prescription is a broken rule and does count, although its cause is lost data.
    Schedules within 2 percent of the best count as equal. Among them the shortest pause wins, then the one
    with fewer extra steps, then the least total damage.
    """
    limit = settings()["schedule"]["max_pause_seconds"] if max_pause_s is None else max_pause_s
    table = [(s, bench.summary(s)) for s in candidates() if s.pause_s <= limit]
    best = min(r["broken_mean"] for _, r in table)
    close = [(s, r) for s, r in table if r["broken_mean"] <= best * 1.02 + 0.05]
    pick = min(close, key=lambda x: (x[0].pause_s, x[0].queue, x[0].repair, x[1]["total_mean"]))
    return pick[0], sorted((r for _, r in table), key=lambda r: (r["broken_mean"], r["total_mean"]))


def pause_curve(bench, schedule):
    """Trade-off between pause time and damage, with everything else unchanged."""
    from dataclasses import replace
    return [bench.summary(replace(schedule, pause_s=p)) for p in settings()["schedule"]["pause_options_seconds"]]
