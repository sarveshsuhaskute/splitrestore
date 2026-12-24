"""FAST engine: rebuilds every store from the event log in memory and checks the result."""
from dataclasses import dataclass

from medroute import handlers
from medroute.context import Ctx, MemoryBackend
from medroute.keys import STORES

from .config import rules_file
from .damage import Damage, Truth, assess
from .plan import BackupPlan
from .repair import repair


@dataclass
class Outcome:
    plan: BackupPlan
    cuts: dict
    damage: Damage
    state: dict  # the idle state after restore
    repairs: list
    dropped: list  # messages that arrived for an order or box that no longer exists


def settle(ctx, backend):
    """Let the app finish all remaining work. Messages concern separate orders and boxes, so order is irrelevant."""
    dropped = []
    while backend.s["queue"]:
        key = min(backend.s["queue"])
        result = handlers.run(handlers.on_message(ctx, backend.s["queue"][key]))
        if result and "not exist" in result:
            dropped.append((key, result))
        del backend.s["queue"][key]
    return dropped


class FastEngine:
    def __init__(self, log, cfg=None, ledger_detail="full"):
        self.log = log
        self.options = log.meta.get("options", ())
        self.ledger_detail = ledger_detail  # what the repair step can read from the payment company
        self.cfg = cfg or rules_file()
        self.truth = Truth(log)
        self.evaluations = 0
        if self.truth.state["queue"]:
            raise ValueError("The log ends with unfinished messages; the disaster must come after the app is idle")

    def restored(self, cuts) -> dict:
        """Every store at its own backup position. A store without a backup comes back empty."""
        state = {s: dict(self.log.state_at(s, cuts[s])) if s in cuts else {} for s in STORES}
        state["ledger"] = dict(self.truth.state["ledger"])
        return state

    def evaluate(self, plan, cuts=None) -> Outcome:
        self.evaluations += 1
        cuts = cuts or plan.cuts(self.log)
        backend = MemoryBackend(self.restored(cuts))
        ctx = Ctx(backend, options=self.options)
        repairs = repair(ctx, self.ledger_detail) if plan.repair else []
        if "outbox" in self.options:
            handlers.relay(ctx)  # the app does this when it starts
        dropped = settle(ctx, backend)
        return Outcome(plan, cuts, assess(backend.s, self.truth, cuts, self.cfg), backend.s, repairs, dropped)

    def no_disaster(self) -> Damage:
        """The control run: the same check on the final state when nothing was wiped."""
        n = len(self.log)
        return assess(self.truth.state, self.truth, {s: n for s in STORES}, self.cfg)
