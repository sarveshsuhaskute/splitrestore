"""REAL engine: loads the running stores, takes real backups, wipes, restores, restarts the app and checks it."""
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from .damage import Damage, assess
from .fast_engine import FastEngine
from .repair import repair


@dataclass
class RealOutcome:
    plan: object
    cuts: dict
    damage: Damage
    state: dict
    repairs: list
    times: dict  # real seconds of every step
    recovery_s: float  # from the end of the wipe until the restarted app is idle again
    backup_records: dict


class EngineError(RuntimeError):
    pass


def recover(dep, backup_id, stores, with_repair, times):
    """Restore, optional repair, restart, finish remaining work. Returns the repair log."""
    def restore(s):
        t = time.perf_counter()
        dep.restore(s, backup_id)
        times[f"restore_{s}"] = time.perf_counter() - t
    t0 = time.perf_counter()
    with ThreadPoolExecutor(4) as ex:
        list(ex.map(restore, stores))
    if "queue" not in stores and hasattr(dep, "prepare_unsaved_queue"):
        dep.prepare_unsaved_queue()
    times["restore"] = time.perf_counter() - t0
    t = time.perf_counter()
    repairs = repair(dep.ctx()) if with_repair else []
    times["repair"] = time.perf_counter() - t
    t = time.perf_counter()
    dep.restart()
    times["restart"] = time.perf_counter() - t
    t = time.perf_counter()
    dep.settle()
    times["finish_work"] = time.perf_counter() - t
    times["recovery"] = time.perf_counter() - t0
    return repairs


def diff(a, b, limit=20):
    """Readable differences between two states."""
    out = []
    for store in sorted(set(a) | set(b)):
        x, y = a.get(store, {}), b.get(store, {})
        out += [f"{store}:{k}: {x.get(k)} != {y.get(k)}" for k in sorted(set(x) | set(y)) if x.get(k) != y.get(k)]
    return out[:limit]


class RealEngine:
    def __init__(self, dep, log):
        self.dep, self.log = dep, log
        self.fast = FastEngine(log)

    def load_ledger(self):
        """The payment company numbers charges itself, so the log is replayed through its normal API."""
        led = self.dep.backend.ledger
        key = (lambda oid: f"process-{oid}") if "idempotency" in self.fast.options else lambda oid: None
        led.new_account()
        payments = [e for e in self.log.events if e.store == "ledger" and e.key.startswith("payment/")]
        captures = [e for e in self.log.events if e.store == "ledger" and e.key.startswith("capture/")]
        for e in payments:
            led.pay(e.value)
        for e in captures:
            led.capture(e.value["order_id"], e.value["amount"], e.value["customer_name"], key(e.value["order_id"]))

    def evaluate(self, plan) -> RealOutcome:
        dep, log, n = self.dep, self.log, len(self.log)
        cuts, backup_id = plan.cuts(log), f"run-{uuid.uuid4().hex[:10]}"
        times, counts = {}, {}
        dep.halt()
        dep.reset()
        dep.set_options(self.fast.options)
        try:
            def fill(store):
                """Bring one store to its backup point, back it up, then write everything that came later."""
                if store == "ledger":
                    return self.load_ledger()
                if store in cuts:
                    at_cut = log.state_at(store, cuts[store])
                    dep.load(store, at_cut)
                    t = time.perf_counter()
                    counts[store] = dep.backup(store, backup_id)
                    times[f"backup_{store}"] = time.perf_counter() - t
                else:
                    at_cut = {}
                if store != "queue":  # at the time of the disaster the queue is empty; the wipe clears it anyway
                    final = log.state_at(store, n)
                    dep.load(store, {k: v for k, v in final.items() if at_cut.get(k) != v})
                    dep.remove(store, at_cut.keys() - final.keys())
            with ThreadPoolExecutor(5) as ex:
                list(ex.map(fill, ("orders", "files", "sensors", "queue", "ledger")))

            before = dep.snapshot()
            problems = [d for d in diff(before, self.fast.truth.state) if not d.startswith("queue:")]
            if problems:
                raise EngineError(f"The stores were not loaded correctly: {problems[:3]}")

            t = time.perf_counter()
            dep.wipe()
            times["wipe"] = time.perf_counter() - t
            repairs = recover(dep, backup_id, list(cuts), plan.repair, times)
            state = dep.snapshot()
        finally:
            dep.drop_backup(backup_id)
        damage = assess(state, self.fast.truth, cuts, self.fast.cfg)
        return RealOutcome(plan, cuts, damage, state, repairs, times, times["recovery"], counts)

    def compare(self, plan):
        """Run both engines on one plan. Any difference is a bug to investigate, so it is returned in full."""
        real, fast = self.evaluate(plan), self.fast.evaluate(plan)
        d = diff(fast.state, real.state)
        same = fast.damage.idents() == real.damage.idents()
        return {"agree": same and not d, "same_findings": same, "state_differences": d}, fast, real
