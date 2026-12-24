"""LIVE mode: real traffic against the running app, with backups taken while customers keep writing.

The fast engine assumes that a backup is an instant copy. A real backup takes time, and writes that arrive
meanwhile may or may not be in it. This module measures the difference.
"""
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

from medroute.http import call

from .damage import assess
from .eventlog import EventLog
from .fast_engine import FastEngine, Outcome
from .plan import BackupPlan
from .real_engine import diff, recover
from .traffic import make_requests


class LiveRun:
    """One disaster, step by step: start_traffic, backup, stop_traffic, wipe, restore, reveal."""

    def __init__(self, dep, seed, profile="normal", speed=20, options=()):
        self.options, self.method = sorted(options), "snapshot"
        self.dep, self.seed, self.profile, self.speed = dep, seed, profile, speed
        self.url = f"{dep.recorder}/runs/{dep.name}"
        self.backup_id = f"live-{uuid.uuid4().hex[:10]}"
        self.marks, self.times, self.errors, self.backup_info = {}, {}, [], {}
        self.sent, self.total = 0, 0
        self.log = self.engine = self.real = self.plan = self.queue_plan = None
        self._stop = threading.Event()
        self._thread = None

    def prepare(self):
        self.dep.halt()
        self.dep.reset()
        self.dep.set_options(self.options)
        self.dep.backend.ledger.new_account()
        self.dep.restart()

    # ---- traffic ----
    def start_traffic(self):
        requests = make_requests(self.seed, self.profile)
        self.total = len(requests)
        call("POST", f"{self.url}/start", {"speed": self.speed, "meta": {"seed": self.seed, "profile": self.profile}})
        self.t0 = time.time()
        self._thread = threading.Thread(target=self._drive, args=(requests,), daemon=True)
        self._thread.start()

    def _drive(self, requests):
        previous = {}  # requests of one customer are sent one after another
        lock = threading.Lock()

        def send(r, before):
            if before:
                before.result()
            try:
                self.dep.request(r.kind, r.body)
                with lock:
                    self.sent += 1
            except Exception as e:
                self.errors.append(f"{r.kind}: {type(e).__name__}: {e}"[:200])

        with ThreadPoolExecutor(16) as ex:
            for r in requests:
                if self._stop.wait(max(0, self.t0 + r.at / 1000 / self.speed - time.time())):
                    break
                who = r.body["box_id"]
                previous[who] = ex.submit(send, r, previous.get(who))

    @property
    def traffic_running(self):
        return bool(self._thread and self._thread.is_alive())

    def vnow(self):
        return int((time.time() - self.t0) * 1000 * self.speed)

    # ---- backup ----
    def backup_store(self, store, seconds=0, method="snapshot"):
        """Back up one store while the app keeps running."""
        begin = call("POST", f"{self.url}/marks", {"mark": "backup_start", "store": store})
        t = time.perf_counter()
        n = self.dep.backup(store, self.backup_id, seconds, method)
        took = time.perf_counter() - t
        end = call("POST", f"{self.url}/marks", {"mark": "backup_end", "store": store})
        self.marks[store] = (begin, end)
        self.backup_info[store] = {"records": n, "seconds": took, "writes_meanwhile": end["seq"] - begin["seq"],
                                   "start": begin["vtime"], "end": end["vtime"]}

    def backup_together(self, seconds, method):
        """Start all backups at the same moment. Any contradiction then comes from the way a backup is taken."""
        self.method = method
        with ThreadPoolExecutor(3) as ex:
            list(ex.map(lambda s: self.backup_store(s, seconds, method), ("orders", "files", "sensors")))

    def backup(self, order, step_s, queue=False, on_step=lambda s: None):
        """Back up the stores in this order, `step_s` virtual seconds apart."""
        first = time.time()
        for i, store in enumerate(order):
            time.sleep(max(0, first + i * step_s / self.speed - time.time()))
            on_step(store)
            self.backup_store(store)
            if queue and store == "orders":
                self.backup_store("queue")

    # ---- disaster ----
    def stop_traffic(self):
        """The app finishes its queue, then the recorder closes the event log."""
        self._stop.set()
        self._thread.join()
        self.dep.settle()
        call("POST", f"{self.url}/stop", {})
        run = call("GET", self.url)
        log = EventLog({"seed": self.seed, "profile": self.profile, "source": f"live traffic on {self.dep.name}",
                        "traffic_end": run["now"], "options": self.options})
        self.last_seq = {}
        for e in run["events"]:
            log.append(e["vtime"], e["store"], e["key"], e["op"], e["value"], e["event"], e["cause"], e["together"])
        self.log = log
        before = self.dep.snapshot()
        final = {s: log.state_at(s, len(log)) for s in ("orders", "files", "sensors", "queue", "ledger")}
        self.recording_differences = diff(final, before)

    def wipe(self):
        self.dep.halt()
        t = time.perf_counter()
        self.dep.wipe()
        self.times["wipe"] = time.perf_counter() - t

    def restore(self, with_repair=False):
        self.repairs = recover(self.dep, self.backup_id, list(self.marks), with_repair, self.times)
        self.with_repair = with_repair

    def reveal(self):
        """Check the restored app and compare it with the fast engine's instant-backup prediction."""
        log = self.log
        self.engine = FastEngine(log)
        start = {s: m[0]["seq"] for s, m in self.marks.items()}
        end = {s: m[1]["seq"] for s, m in self.marks.items()}
        t = {s: m[0]["vtime"] for s, m in self.marks.items()}
        self.plan = BackupPlan(t["orders"], t["files"], t["sensors"], t.get("queue"), repair=self.with_repair)
        state = self.dep.snapshot()
        # A page-by-page export contains rows from the whole time of the backup, so its end decides what it could see
        seen = {s: end[s] if self.method == "scan" and s in ("orders", "sensors") else start[s] for s in start}
        damage = assess(state, self.engine.truth, seen, self.engine.cfg)
        self.real = Outcome(self.plan, start, damage, state, self.repairs, [])
        fast_start, fast_end = (self.engine.evaluate(self.plan, c) for c in (start, end))
        self.comparison = {
            "real": {"counts": damage.counts, "total": damage.total},
            "fast_at_backup_start": {"counts": fast_start.damage.counts, "total": fast_start.damage.total},
            "fast_at_backup_end": {"counts": fast_end.damage.counts, "total": fast_end.damage.total},
            "broken_rules": len(damage.broken_rules), "broken_rules_predicted": len(fast_start.damage.broken_rules),
            "same_findings_as_start": damage.idents() == fast_start.damage.idents(),
            "same_findings_as_end": damage.idents() == fast_end.damage.idents(),
            "record_differences_to_start": len(diff(fast_start.state, state, 10**6)),
            "record_differences_to_end": len(diff(fast_end.state, state, 10**6)),
            "backups": self.backup_info, "recording_differences": self.recording_differences,
            "request_errors": len(self.errors), "events": len(log),
        }
        return self.real

    def cleanup(self):
        self.dep.drop_backup(self.backup_id)


def run_live(dep, seed, profile="normal", speed=20, order=("files", "sensors", "orders"), step_s=60, at=0.6, repair=False,
             options=(), slow=None):
    """The whole live disaster without anybody clicking. `slow` = (seconds, method) starts all backups together."""
    r = LiveRun(dep, seed, profile, speed, options)
    r.prepare()
    r.start_traffic()
    end = make_requests(seed, profile)[-1].at
    time.sleep(end * at / 1000 / speed)
    if slow is None:
        r.backup(order, step_s)
    else:
        r.backup_together(*slow)
    r._thread.join()
    r.stop_traffic()
    r.wipe()
    r.restore(repair)
    r.reveal()
    r.cleanup()
    return r
