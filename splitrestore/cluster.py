"""SplitRestore inside Kubernetes:  python -m splitrestore.cluster init|watch|backup|wipe|restore|repair|check|reset

`watch` checks the correctness rules again and again and gives the result to Prometheus. Kubernetes knows whether a
process answers. Only these rules know whether the data makes sense.

Starting and stopping the app is the job of Kubernetes, so the commands here only touch the stores.
"""
import argparse
import json
import os
import time
import urllib.request
import uuid

from medroute.selfhosted import DATABASES

from .config import rules_file
from .deployments.base import wait_for
from .deployments.private import PrivateDeployment
from .repair import repair
from .rules import check
from .safety import assert_local, assert_own_postgres, assert_owned

STORES = ("files", "sensors", "orders")  # the usual backup order of this project
LATEST = "latest-good"  # name of the note that points to the newest backup that could be read back
KEEP = 3  # older backups are deleted
# A job that still waits in the queue can repair these. They count only while the queue is empty.
QUEUE_CAN_FIX = {"hot_reading_has_alert", "alerted_box_is_unsafe", "paid_order_is_finished"}


class ClusterDeployment(PrivateDeployment):
    """The same stores behind Kubernetes Services with the same names. The app is started and stopped by Kubernetes."""

    def guard(self):
        for url in (self.dsn, self.env["SR_S3_URL"], self.env["SR_RABBIT_URL"]):
            assert_local(url)
        with self.admin() as c:
            assert_own_postgres(c)

    # ---- backups ----
    def save(self, gap=0):
        """Back up the stores one after another, `gap` seconds apart, and read everything back.

        Only a backup that can be decrypted again counts as good."""
        name, counts = f"k8s-{int(time.time())}-{uuid.uuid4().hex[:6]}", {}
        started = time.time()
        for i, store in enumerate(STORES):
            time.sleep(gap if i else 0)
            counts[store] = self.backup(store, name)
            print(f"{time.strftime('%H:%M:%S')} {store}: {counts[store]} records saved", flush=True)
        for store in ("sensors", "orders"):
            self.get_backup(f"{name}/{store}")
        for key in self.get_backup(f"{name}/files.manifest")["keys"]:
            self._read_sealed(f"{name}/files/{key}.json")
        old = (self.latest() or {}).get("kept", [])
        kept = [*old, name][-KEEP:]
        self.put_backup(LATEST, {"name": name, "started": started, "finished": time.time(), "records": counts, "kept": kept})
        for n in old:
            if n not in kept:
                self.drop_backup(n)
        print(f"Backup {name} was read back completely", flush=True)

    def latest(self):
        try:
            return self.get_backup(LATEST)
        except self.backend.files.c.exceptions.NoSuchKey:
            return None

    def empty(self):
        """Like the reset of the other deployments, but without waiting for containers that Compose would start."""
        self.reset()
        self.backend.ledger.new_account()

    def initialise(self):
        """Create what is missing and never delete anything: this also runs on every update of the cluster."""
        c = self.backend.files.c
        wait_for(self.stores_answer, 240, "the stores", every=2)
        self.guard()
        have = {b["Name"] for b in c.list_buckets()["Buckets"]}
        for b in (self.backend.files.bucket, self.bucket_backup):
            if assert_owned(b) not in have:
                c.create_bucket(Bucket=b)
        for s in DATABASES:
            self._create_db(s)
        self._create_queue()

    def stores_answer(self):
        try:
            self.admin().close()
            self.backend.files.c.list_buckets()
            self.backend._channel()
            return True
        except Exception as e:
            print(f"Waiting: {type(e).__name__}: {str(e)[:100]}", flush=True)
            return False


class Watcher:
    """Turns single looks at the stores into a result one can trust.

    The stores are read while customers keep writing, so an order may be read before its invoice. A problem therefore
    counts only if two looks in a row find the same one."""

    def __init__(self):
        self.before = set()

    def look(self, state, waiting):
        now = {v for v in check(state) if not (waiting and v.rule in QUEUE_CAN_FIX)}
        sure, self.before = now & self.before, now
        return sure


def watch(dep, every):
    from prometheus_client import Gauge, start_http_server
    broken = Gauge("splitrestore_broken_rules", "Records that break a correctness rule", ["rule", "category", "severity"])
    ok = Gauge("splitrestore_check_ok", "1 if the last look at the stores worked")
    checked = Gauge("splitrestore_last_check_timestamp_seconds", "Time of the last look that worked")
    took = Gauge("splitrestore_check_duration_seconds", "Duration of the last look")
    backup = Gauge("splitrestore_last_good_backup_timestamp_seconds", "Time of the newest backup that could be read back")
    rules, watcher, looks = rules_file()["rules"], Watcher(), 0
    start_http_server(int(os.environ.get("SR_METRICS_PORT", 9000)))
    while True:
        t = time.time()
        try:
            waiting = dep._ready_messages()
            sure = watcher.look(dep.snapshot(), waiting)
            looks += 1
            if looks > 1:  # one look proves nothing yet
                for r in rules:
                    broken.labels(r["id"], r["category"], r["severity"]).set(sum(v.rule == r["id"] for v in sure))
                ok.set(1)
                checked.set(time.time())
            if last := dep.latest():
                backup.set(last["started"])  # data written after the START may be missing, so this is the honest age
        except Exception as e:
            # No old green light: without a fresh look there is no result at all
            broken.clear()
            ok.set(0)
            watcher.before, looks = set(), 0
            print(f"Look failed: {type(e).__name__}: {str(e)[:200]}", flush=True)
        took.set(time.time() - t)
        time.sleep(max(1, every - (time.time() - t)))


def report(dep):
    """One look at a quiet app, as JSON for the test scripts."""
    state, out = dep.snapshot(), {}
    for v in check(state):
        out[v.rule] = out.get(v.rule, 0) + 1
    orders = [o for k, o in state["orders"].items() if k.startswith("order/")]
    captures = {}
    for k in state["ledger"]:
        if k.startswith("capture/"):
            captures[k.split("/")[1]] = captures.get(k.split("/")[1], 0) + 1
    print(json.dumps({"broken_rules": out, "orders": len(orders), "completed": sum(o["status"] == "COMPLETED" for o in orders),
                      "outbox": sum(k.startswith("outbox/") for s in ("orders", "sensors") for k in state[s]),
                      "payments": sum(k.startswith("payment/") for k in state["ledger"]),
                      "double_charges": sum(n > 1 for n in captures.values()), "queue": len(state["queue"])}))


def restore(dep):
    last = dep.latest()
    if not last:
        raise SystemExit("There is no good backup")
    t = time.time()
    for store in STORES:
        dep.restore(store, last["name"])
    dep.prepare_unsaved_queue()
    print(json.dumps({"backup": last["name"], "seconds": round(time.time() - t, 2)}))


def alive(url="http://127.0.0.1:9000/metrics", limit=90):
    """Readiness of the watcher itself: a watcher that cannot look must not seem healthy."""
    text = urllib.request.urlopen(url, timeout=3).read().decode()
    last = next(float(x.split()[1]) for x in text.splitlines() if x.startswith("splitrestore_last_check_timestamp_seconds "))
    raise SystemExit(0 if time.time() - last < limit else 1)


def main():
    p = argparse.ArgumentParser(prog="splitrestore.cluster")
    p.add_argument("command", choices=("init", "watch", "backup", "wipe", "restore", "repair", "check", "reset", "alive"))
    p.add_argument("--every", type=float, default=10, help="watch: seconds between two looks")
    p.add_argument("--gap", type=float, default=0, help="backup: seconds between two stores")
    a = p.parse_args()
    if a.command == "alive":
        alive()
    dep = ClusterDeployment()
    if a.command == "repair":
        print(json.dumps({"corrections": len(repair(dep.ctx()))}))
    else:
        {"init": dep.initialise, "watch": lambda: watch(dep, a.every), "backup": lambda: dep.save(a.gap), "wipe": dep.wipe,
         "restore": lambda: restore(dep), "check": lambda: report(dep), "reset": dep.empty}[a.command]()


if __name__ == "__main__":
    main()
