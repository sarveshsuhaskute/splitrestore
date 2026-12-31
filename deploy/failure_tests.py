"""Breaks the running platform on purpose and measures what happens:  .venv/bin/python deploy/failure_tests.py [name ...]

Every test empties MedRoute's stores in the kind cluster first. The Compose version has its own stores and is not touched.
Results go to deploy/results/failures.json and deploy/results/FAILURES.md. Nothing in results/ is changed.
"""
import http.client
import json
import os
import platform
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "deploy" / "results"
CONTEXT, API, PROM = "kind-medroute", ("127.0.0.1", 47410), "http://127.0.0.1:47411"
RATE = 4  # new customers per second. Two workers can finish about six orders per second

# Written before the first run.
PREDICTIONS = {
    "baseline": "No failed request, no alert, no broken rule.",
    "worker": "A new pod within seconds. Its unfinished job goes back to the queue and runs again. No order is lost or charged twice. No alert.",
    "api": "The other pod keeps answering. Only requests inside the killed pod fail, and one more try succeeds. No alert.",
    "no-workers": "Customers notice nothing, no request fails. The queue grows, and JobsNotProcessed fires after about 45 s (12 s for 50 jobs + 30 s).",
    "queue": "Checkouts fail. ApiFailing fires after about 30 s. When the queue is back, all saved orders are completed.",
    "release": "The new pod never becomes ready, so the old pods stay and no request fails. Kubernetes reports the failure after 60 s, but does not roll back by itself.",
    "restore": "All pods are ready and all requests work, but orders without prescriptions and payments without orders exist. Only DataIncorrect fires.",
}


def kubectl(*args, check=True):
    r = subprocess.run(["kubectl", "--context", CONTEXT, "-n", "medroute", *args], capture_output=True, text=True)
    if check and r.returncode:
        raise RuntimeError(f"kubectl {' '.join(args[:4])}: {r.stderr[-300:]}")
    return r.stdout


def splitrestore(*args):
    """Runs a SplitRestore command inside the checker pod, which can reach all stores."""
    return kubectl("exec", "deploy/checker", "--", "python", "-m", "splitrestore.cluster", *args)


def look():
    return json.loads(splitrestore("check").strip().splitlines()[-1])


def query(expr):
    with urlopen(f"{PROM}/api/v1/query?query={quote(expr)}", timeout=5) as r:
        return json.load(r)["data"]["result"]


def number(expr):
    r = query(expr)
    return float(r[0]["value"][1]) if r else None


def pods(app):
    out = []
    for p in json.loads(kubectl("get", "pods", "-l", f"app={app}", "-o", "json"))["items"]:
        ready = any(c["type"] == "Ready" and c["status"] == "True" for c in p["status"].get("conditions", []))
        out.append({"name": p["metadata"]["name"], "ready": ready and "deletionTimestamp" not in p["metadata"]})
    return out


def ready(app, n):
    return sum(p["ready"] for p in pods(app)) >= n


def wait(fn, timeout, what, every=0.3):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if v := fn():
            return v
        time.sleep(every)
    raise TimeoutError(f"{what}: not reached within {timeout} s")


class Alerts(threading.Thread):
    """Notes when each alert starts and stops firing."""

    def __init__(self):
        super().__init__(daemon=True)
        self.log, self.now, self.stop = [], set(), threading.Event()
        self.start()

    def run(self):
        while not self.stop.wait(0.5):
            try:
                with urlopen(f"{PROM}/api/v1/alerts", timeout=3) as r:
                    firing = {a["labels"]["alertname"] for a in json.load(r)["data"]["alerts"] if a["state"] == "firing"}
            except OSError:
                continue
            t = time.monotonic()
            self.log += [(t, a, "firing") for a in firing - self.now] + [(t, a, "ended") for a in self.now - firing]
            self.now = firing

    def when(self, name, what, after, timeout):
        """Seconds from `after` until the alert starts or stops."""
        find = lambda: next((t for t, a, w in self.log if a == name and w == what and t >= after), None)
        return round(wait(find, timeout, f"{name} {what}") - after, 1)

    def names(self, after):
        return sorted({a for t, a, w in self.log if w == "firing" and t >= after})


class Load(threading.Thread):
    """New customers arrive at a fixed rate, whether the app answers or not. Each one uploads a prescription, pays, and
    has a sensor reading. A customer whose request fails tries again up to three times, half a second apart."""

    def __init__(self, seconds, name, rate=RATE):
        super().__init__(daemon=True)
        self.seconds, self.name_, self.rate = seconds, name, rate
        self.first, self.lost, self.customers, self.lock = [], [], 0, threading.Lock()
        self.halt = threading.Event()
        self.t0 = time.monotonic()
        self.start()

    def post(self, kind, body):
        t = time.monotonic()
        c = http.client.HTTPConnection(*API, timeout=10)  # a new connection each time, like a new customer
        try:
            c.request("POST", f"/requests/{kind}", json.dumps(body), {"Content-Type": "application/json"})
            r = c.getresponse()
            r.read()
            error = None if r.status == 200 else f"HTTP {r.status}"
        except (OSError, http.client.HTTPException) as e:
            error = type(e).__name__
        finally:
            c.close()
        return t, time.monotonic() - t, error

    def request(self, kind, body):
        for attempt in range(4):
            result = self.post(kind, body)
            if attempt == 0:
                with self.lock:
                    self.first.append(result)
            if not result[2]:
                return True
            time.sleep(0.5)
        with self.lock:
            self.lost.append((kind, result[2]))
        return False

    def customer(self, n):
        oid, box = f"O-{self.name_}{n:04d}", f"B-{self.name_}{n:04d}"
        r = {"order_id": oid, "box_id": box, "customer_name": "Test Customer", "medicine": "Insulin", "amount": 10_000}
        self.request("upload_prescription", r) and self.request("checkout", r) and \
            self.request("sensor_reading", {"box_id": box, "n": 1, "temp_dc": 95 if n % 10 == 0 else 40})

    def run(self):
        with ThreadPoolExecutor(64) as ex:
            while (gone := time.monotonic() - self.t0) < self.seconds and not self.halt.is_set():
                if gone * self.rate >= self.customers:
                    ex.submit(self.customer, self.customers)
                    self.customers += 1
                else:
                    time.sleep(0.01)

    def result(self):
        self.join()
        ok = sorted(d for _, d, e in self.first if not e)
        return {"requests": len(self.first), "failed_first_try": sum(bool(e) for *_, e in self.first), "lost_requests": len(self.lost),
                "errors": sorted({e for *_, e in self.first if e}), "p95_ms": round(1000 * ok[int(len(ok) * 0.95)], 1) if ok else None}


def settle(timeout=90):
    """Wait until nothing changes any more: all orders completed, or the same orders open three times in a row."""
    last, same = None, 0
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        now = look()
        if now["queue"] == 0 and now["orders"] == now["completed"] and not now["outbox"]:
            return now
        same = same + 1 if now == last else 0
        if same >= 3:
            return now
        last = now
        time.sleep(1)
    return last


def after(load):
    load.join()  # first all customers, then the look at their orders
    end = settle()
    return {**load.result(), "orders": end["orders"], "unfinished_orders": end["orders"] - end["completed"], "double_charges": end["double_charges"],
            "broken_rules": end["broken_rules"]}


def since(t):
    return round(time.monotonic() - t, 1)


# ---------------------------------------------------------------- tests
def baseline(alerts, i):
    load, t = Load(30, f"b{i}-"), time.monotonic()
    out = after(load)
    return {**out, "alerts": alerts.names(t), "detected_s": None, "recovered_s": None}


def kill_one(app, n):
    def test(alerts, i):
        load, t0 = Load(25, f"{app[0]}{i}-"), time.monotonic()
        time.sleep(8)
        before = {p["name"] for p in pods(app)}
        victim, t = sorted(before)[0], time.monotonic()
        kubectl("delete", "pod", victim, "--force", "--grace-period=0", "--wait=false")
        wait(lambda: {p["name"] for p in pods(app)} - before, 30, "a replacement", every=0.1)
        detected = since(t)
        wait(lambda: ready(app, n), 60, f"{n} ready pods", every=0.1)
        return {"detected_s": detected, "recovered_s": since(t), "detected_by": "Kubernetes", **after(load), "alerts": alerts.names(t0)}
    return test


def no_workers(alerts, i):
    load, t0 = Load(60, "n-"), time.monotonic()
    time.sleep(5)
    t = time.monotonic()
    kubectl("scale", "deployment/worker", "--replicas=0")
    try:
        detected = alerts.when("JobsNotProcessed", "firing", t, 90)
        peak = number("sum(rabbitmq_queue_messages)")
    finally:
        back = time.monotonic()
        kubectl("scale", "deployment/worker", "--replicas=2")
    recovered = alerts.when("JobsNotProcessed", "ended", back, 120)
    return {"detected_s": detected, "recovered_s": recovered, "detected_by": "JobsNotProcessed", "jobs_waiting_at_alert": peak,
            **after(load), "alerts": alerts.names(t0)}


def queue(alerts, i):
    load, t0 = Load(75, "q-"), time.monotonic()
    time.sleep(8)
    t = time.monotonic()
    kubectl("scale", "statefulset/rabbitmq", "--replicas=0")
    try:
        detected = alerts.when("ApiFailing", "firing", t, 90)
    finally:
        back = time.monotonic()
        kubectl("scale", "statefulset/rabbitmq", "--replicas=1")
    wait(lambda: load.first[-8:] and not any(e for *_, e in load.first[-8:]), 60, "requests that work again")
    recovered, end_of_alert = since(back), alerts.when("ApiFailing", "ended", back, 120)
    out = after(load)
    # Is something left that no health check shows?
    found = None
    if out["broken_rules"]:
        found = {a["metric"]["rule"]: int(float(a["value"][1])) for a in wait(lambda: query("splitrestore_broken_rules > 0"), 60, "the checker's result")}
    t2 = time.monotonic()
    kubectl("rollout", "restart", "deployment/api")  # at its start the API sends every job of its outbox again
    kubectl("rollout", "status", "deployment/api", "--timeout=90s")
    end = settle()
    return {"detected_s": detected, "recovered_s": recovered, "detected_by": "ApiFailing", "alert_ended_s": end_of_alert, **out,
            "found_by_checker": found, "repair": "restart of the API", "repair_s": since(t2), "unfinished_after_repair": end["orders"] - end["completed"],
            "broken_after_repair": end["broken_rules"], "double_charges": end["double_charges"], "alerts": alerts.names(t0)}


def release(alerts, i):
    subprocess.run("docker build -q -t medroute-app:1.1.0-broken -f deploy/broken.Dockerfile deploy && docker save medroute-app:1.1.0-broken | "
                   "docker exec -i medroute-control-plane ctr -n k8s.io images import -", shell=True, check=True, capture_output=True, cwd=ROOT)
    load, t0 = Load(100, "r-", rate=2), time.monotonic()
    time.sleep(5)
    t = time.monotonic()
    kubectl("set", "image", "deployment/api", "api=medroute-app:1.1.0-broken")

    def reported():
        c = json.loads(kubectl("get", "deployment/api", "-o", "json"))["status"]["conditions"]
        return any(x["type"] == "Progressing" and x["status"] == "False" for x in c)
    try:
        wait(reported, 120, "a failed update")
        detected = since(t)
        state, bad = [p["ready"] for p in pods("api")], next(p["name"] for p in pods("api") if not p["ready"])
        # Ask the broken pod itself: the probe only reports "503", the answer says why
        reason = kubectl("exec", bad, "--", "python", "-c", "import urllib.request as u, urllib.error as e\ntry: u.urlopen('http://localhost:8000/ready')\n"
                         "except e.HTTPError as x: print(x.code, x.read().decode())").strip()
    finally:
        back = time.monotonic()
        kubectl("rollout", "undo", "deployment/api")
    kubectl("rollout", "status", "deployment/api", "--timeout=90s")
    recovered = since(back)
    load.halt.set()
    return {"detected_s": detected, "recovered_s": recovered, "detected_by": "Deployment status (progressDeadlineSeconds)", "ready_during_failure": state,
            "reason": reason, **after(load), "alerts": alerts.names(t0)}


def restore(alerts, i):
    """The key demo. The three stores are backed up 15 s apart, as separate backup jobs would do it."""
    load, t0 = Load(55, "d-"), time.monotonic()
    time.sleep(5)
    print(splitrestore("backup", "--gap", "15"), flush=True)
    load.join()
    before = settle()
    control = before["broken_rules"]
    kubectl("scale", "deployment/api", "deployment/worker", "--replicas=0")
    wait(lambda: not pods("api") and not pods("worker"), 60, "the app to stop")
    splitrestore("wipe")
    t = time.monotonic()
    print(splitrestore("restore"), flush=True)
    kubectl("scale", "deployment/api", "deployment/worker", "--replicas=2")
    wait(lambda: ready("api", 2) and ready("worker", 2), 90, "the app")
    running = since(t)
    wrong_after = alerts.when("DataIncorrect", "firing", t, 90)
    alerts.when("ApiFailing", "ended", t0, 60) if "ApiFailing" in alerts.now else None  # it fired while the app was stopped on purpose
    second = Load(20, "e-")
    out = second.result()
    time.sleep(6)  # one more scrape
    everything = {
        "pods_not_ready": sum(not p["ready"] for a in ("api", "worker", "checker", "postgres", "rabbitmq", "seaweedfs", "ledger") for p in pods(a)),
        "restarts": number('sum(increase(kube_pod_container_status_restarts_total{namespace="medroute"}[2m]))'),
        "scrape_targets_down": number('count(up{namespace="medroute"} == 0) or vector(0)'),
        "failed_requests": out["failed_first_try"], "requests": out["requests"],
        "jobs_waiting": number("sum(rabbitmq_queue_messages)"), "firing_alerts": sorted(alerts.now)}
    if os.environ.get("SHOT"):
        print("Waiting for the screenshot", flush=True)
        wait(lambda: Path(os.environ["SHOT"]).exists(), 600, "the screenshot")
    end = settle()
    t2 = time.monotonic()
    fixed = json.loads(splitrestore("repair").strip().splitlines()[-1])
    last = settle()
    return {"detected_s": wrong_after, "recovered_s": running, "detected_by": "DataIncorrect", **out, "broken_before_the_disaster": control,
            "orders_before": before["orders"], "orders": end["orders"], "unfinished_orders": end["orders"] - end["completed"],
            "double_charges": end["double_charges"], "health_after_restore": everything, "broken_rules": end["broken_rules"],
            "repair": f"SplitRestore's repair step, {fixed['corrections']} corrections", "repair_s": since(t2),
            "broken_after_repair": last["broken_rules"], "alerts": alerts.names(t)}


TESTS = {"baseline": (baseline, 1), "worker": (kill_one("worker", 2), 3), "api": (kill_one("api", 2), 3), "no-workers": (no_workers, 1),
         "queue": (queue, 1), "release": (release, 1), "restore": (restore, 1)}
TITLES = {"baseline": "Nothing (control)", "worker": "Kill one of two workers", "api": "Kill one of two API pods under load",
          "no-workers": "Stop all workers", "queue": "Stop the queue", "release": "Release a broken version", "restore": "Restore backups taken 15 s apart"}


def settings():
    mac = lambda k: subprocess.run(["sysctl", "-n", k], capture_output=True, text=True).stdout.strip()
    d = json.loads(subprocess.run(["docker", "info", "--format", "{{json .}}"], capture_output=True, text=True).stdout)
    v = json.loads(kubectl("version", "-o", "json"))["serverVersion"]["gitVersion"]
    return {"machine": f"{mac('machdep.cpu.brand_string')}, {int(mac('hw.memsize')) // 2**30} GB RAM, macOS {platform.mac_ver()[0]}",
            "docker": f"Docker {d['ServerVersion']}, {d['NCPU']} CPUs, {d['MemTotal'] / 2**30:.1f} GiB, {d['ContainersRunning']} containers running",
            "kubernetes": f"{v} in kind, one node", "load": f"{RATE} new customers per second (release: 2), three requests each",
            "app": "2 API pods, 2 workers, every write of a worker takes an invented 0.1 s", "prometheus": "scrape and evaluation every 5 s"}


def span(values):
    v = [x for x in values if x is not None]
    return "-" if not v else f"{v[0]}" if len(set(v)) == 1 else f"{min(v)} to {max(v)}"


def write(data):
    OUT.mkdir(exist_ok=True)
    (OUT / "failures.json").write_text(json.dumps(data, indent=1) + "\n")
    lines = ["# Measured failures", "", "Written by `deploy/failure_tests.py`. Every number was measured on one laptop. It says how this setup behaves,",
             "not how a real cluster would.", ""]
    lines += [f"- {k.capitalize()}: {v}" for k, v in data["settings"].items()]
    lines += ["", "| What we broke | Runs | Detected after | Detected by | Recovered after | Requests | Failed at first try | Lost after 3 more tries | Orders unfinished | Double charges |",
              "|---|---|---|---|---|---|---|---|---|---|"]
    for name in TESTS:
        if rs := data["tests"].get(name, {}).get("runs"):
            col = lambda k: span([r.get(k) for r in rs])
            sec = lambda k: col(k) + (" s" if col(k) != "-" else "")
            recovered = sec("recovered_s")
            if "repair" in rs[0]:  # running again is not the same as right again
                left = sum(sum(r["broken_after_repair"].values()) for r in rs)
                recovered += f" until it runs. Data repaired in {sec('repair_s')}, " + (f"{left} records stay wrong" if left else "nothing left wrong")
            lines.append(f"| {TITLES[name]} | {len(rs)} | {sec('detected_s')} | {rs[0].get('detected_by', '-')} | {recovered} | {sum(r['requests'] for r in rs)} | "
                         f"{sum(r['failed_first_try'] for r in rs)} | {sum(r['lost_requests'] for r in rs)} | {sum(r['unfinished_orders'] for r in rs)} | {sum(r['double_charges'] for r in rs)} |")
    lines += ["", "*Detected* counts from the failure. *Recovered* counts from the failure for the two kill tests, and otherwise from the moment somebody",
              "acted (started it again, rolled back, or began the restore). The last three columns are totals of all runs.", "", "## Prediction and result", ""]
    for name in TESTS:
        if t := data["tests"].get(name):
            r = t["runs"][-1]
            lines += [f"**{TITLES[name]}**", "", f"- Predicted: {t['prediction']}", f"- Alerts that fired: {', '.join(r['alerts']) or 'none'}",
                      f"- Broken rules afterwards: {json.dumps(r['broken_rules']) if r['broken_rules'] else 'none'}"]
            if "reason" in r:
                lines.append(f"- What the broken pod answered: `{r['reason']}`")
            if h := r.get("health_after_restore"):
                lines += [f"- Health while the data was wrong: {h['pods_not_ready']} pods not ready, {h['restarts'] or 0:.0f} restarts, {h['scrape_targets_down']:.0f} "
                          f"targets down, {h['failed_requests']} of {h['requests']} requests failed, {h['jobs_waiting']:.0f} jobs waiting. Firing: {', '.join(h['firing_alerts'])}",
                          f"- Broken rules before the disaster: {json.dumps(r['broken_before_the_disaster']) if r['broken_before_the_disaster'] else 'none'}"]
            if "repair" in r:
                lines.append(f"- After the repair ({r['repair']}, {r['repair_s']} s): {json.dumps(r['broken_after_repair']) if r['broken_after_repair'] else 'no broken rule'}")
            lines.append("")
    (OUT / "FAILURES.md").write_text("\n".join(lines))


def main():
    names = sys.argv[1:] or list(TESTS)
    f = OUT / "failures.json"
    data = json.loads(f.read_text()) if f.exists() else {"tests": {}}
    data["settings"] = settings()
    kubectl("patch", "cronjob/backup", "-p", '{"spec":{"suspend":true}}')  # a scheduled backup would replace the one of the demo
    alerts = Alerts()
    try:
        for name in names:
            fn, repeats = TESTS[name]
            runs = []
            for i in range(repeats):
                splitrestore("reset")
                wait(lambda: not alerts.now and ready("api", 2) and ready("worker", 2), 120, "a quiet start")
                print(f"\n=== {TITLES[name]} ({i + 1}/{repeats})\nPredicted: {PREDICTIONS[name]}", flush=True)
                runs.append(fn(alerts, i))
                print("Measured:", json.dumps(runs[-1]), flush=True)
            data["tests"][name] = {"prediction": PREDICTIONS[name], "runs": runs}
            write(data)
    finally:
        kubectl("patch", "cronjob/backup", "-p", '{"spec":{"suspend":false}}')
        alerts.stop.set()


if __name__ == "__main__":
    main()
