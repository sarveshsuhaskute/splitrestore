"""E9: scaling, failover and autoscaling of the private app on a real one-node Kubernetes cluster (k3s in Docker).

python -m experiments.k8s        (started by `make k8s`, which also stops the Compose workers)

Only the app runs in the cluster. The stores are the same ones that the private deployment uses.
"""
import json
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import yaml

from medroute.http import call
from splitrestore.config import ROOT
from splitrestore.deployments.base import wait_for
from splitrestore.deployments.private import PrivateDeployment
from splitrestore.rules import check

from .common import save_part, spread, write_csv

STEP_SECONDS = 0.15  # invented duration of every write of a worker, stands for a slow payment company
SCALING_ORDERS, FAILOVER_ORDERS = 80, 160
REPEATS = 5
API_THREADS = 6  # each thread holds two database connections, and PostgreSQL allows only 100 in total
WORKERS = 4


def sh(*args, data=None):
    r = subprocess.run(args, input=data, capture_output=True, cwd=ROOT)
    if r.returncode:
        raise RuntimeError(f"{' '.join(args[:8])}: {r.stderr.decode()[-400:]}")
    return r.stdout.decode()


def kubectl(*args, data=None):
    return sh("docker", "compose", "exec", "-T", "k3s", "kubectl", "-n", "medroute", *args, data=data)


def pods(app):
    items = json.loads(kubectl("get", "pods", "-l", f"app={app}", "-o", "json"))["items"]
    ready = lambda p: any(c["type"] == "Ready" and c["status"] == "True" for c in p["status"].get("conditions", []))
    return [p["metadata"]["name"] for p in items if ready(p) and "deletionTimestamp" not in p["metadata"]]


def scale(app, n):
    kubectl("scale", f"deployment/{app}", f"--replicas={n}")
    wait_for(lambda: len(json.loads(kubectl("get", "pods", "-l", f"app={app}", "-o", "json"))["items"]) == n
             and len(pods(app)) == n, 180, f"{n} {app} pods", every=0.5)


def address(service):
    cid = sh("docker", "compose", "ps", "-q", service).strip()
    return sh("docker", "inspect", cid, "--format", '{{(index .NetworkSettings.Networks "splitrestore-net").IPAddress}}').strip()


def deploy(dep):
    wait_for(lambda: "Ready" in sh("docker", "compose", "exec", "-T", "k3s", "sh", "-c",
                                   "kubectl get nodes --no-headers 2>/dev/null || true").split(), 180, "the cluster", every=1)
    image = subprocess.Popen(["docker", "save", "splitrestore-app:local"], stdout=subprocess.PIPE)
    subprocess.run(["docker", "compose", "exec", "-T", "k3s", "ctr", "-n", "k8s.io", "images", "import", "-"], stdin=image.stdout,
                   check=True, capture_output=True, cwd=ROOT)
    hosts = [{"ip": address(s), "hostnames": [s]} for s in ("postgres", "seaweedfs", "rabbitmq", "ledger", "recorder")]
    text = (ROOT / "infra" / "k8s" / "medroute.yaml").read_text().replace("__HOSTS__", json.dumps(hosts))
    docs = list(yaml.safe_load_all(text))
    pw = dict(line.split("=", 1) for line in (ROOT / ".env").read_text().split() if "=" in line)
    env = {"SR_PG_DSN": f"postgresql://medroute:{pw['POSTGRES_PASSWORD']}@postgres:5432", "SR_S3_URL": "https://seaweedfs:8333",
           "SR_S3_KEY": pw["S3_KEY"], "SR_S3_SECRET": pw["S3_SECRET"], "SR_CA_FILE": "/ca/ca.crt",
           "SR_RABBIT_URL": f"amqps://medroute:{pw['RABBITMQ_PASSWORD']}@rabbitmq:5671/%2F",
           "SR_LEDGER_URL": "http://ledger:8000", "SR_RECORDER_URL": "http://recorder:8000", "SR_STEP_SECONDS": str(STEP_SECONDS), "SR_API_THREADS": str(API_THREADS)}
    docs[1:1] = [{"apiVersion": "v1", "kind": "Secret", "metadata": {"name": "app", "namespace": "medroute"}, "stringData": env},
                 {"apiVersion": "v1", "kind": "ConfigMap", "metadata": {"name": "ca", "namespace": "medroute"},
                  "data": {"ca.crt": (ROOT / "var" / "ca.crt").read_text()}}]
    kubectl("apply", "-f", "-", data=yaml.safe_dump_all(docs).encode())
    kubectl("rollout", "restart", "deployment/api", "deployment/worker")
    kubectl("rollout", "status", "deployment/api", "--timeout=180s")
    kubectl("rollout", "status", "deployment/worker", "--timeout=180s")


def backlog(dep, orders, options=()):
    """A queue full of paid orders, like after a restore. Returns their numbers."""
    scale("worker", 0)
    dep.reset()
    dep.set_options(options)
    dep.backend.ledger.new_account()
    ids = [f"O-{i:03d}" for i in range(orders)]
    row = lambda o: {"order_id": o, "box_id": f"B-{o[2:]}", "customer_name": "Test Customer", "amount": 10_000}
    dep.load("files", {f"prescriptions/{o}": {"order_id": o} for o in ids})
    dep.load("orders", {**{f"order/{o}": {**row(o), "status": "PAID", "prescription_key": f"prescriptions/{o}"} for o in ids},
                        **{f"box/B-{o[2:]}": {"box_id": f"B-{o[2:]}", "order_id": o, "customer_name": "Test Customer", "status": "SAFE"} for o in ids}})
    with ThreadPoolExecutor(8) as ex:
        list(ex.map(lambda o: dep.backend.ledger.pay({"payment_id": f"PAY-{o}", **row(o), "status": "SUCCESS"}), ids))
    return ids


def fill_queue(dep, ids):
    dep.load("queue", {f"msg/process-{o}": {"type": "process_order", "order_id": o} for o in ids})


def completed(dep):
    return dep.backend.pg["orders"].conn.execute("select count(*) as n from orders where status = 'COMPLETED'").fetchone()["n"]


def drain(dep, ids):
    """Queue all jobs and wait until every order is completed. Returns the seconds."""
    t = time.monotonic()
    fill_queue(dep, ids)
    wait_for(lambda: completed(dep) == len(ids), 240, "all orders to be completed", every=0.1)
    return time.monotonic() - t


def broken(dep):
    out = {}
    for v in check(dep.snapshot()):
        out[v.rule] = out.get(v.rule, 0) + 1
    return out


def scaling(dep):
    rows = []
    for repeat in range(REPEATS):
        for n in (1, 2, 4, 8):
            ids = backlog(dep, SCALING_ORDERS)
            scale("worker", n)
            s = drain(dep, ids)
            time.sleep(1)
            rows.append({"repeat": repeat, "workers": n, "seconds": s, "broken_rules": sum(broken(dep).values())})
            print("scaling", rows[-1], flush=True)
    write_csv("e9_scaling", rows)
    base = spread([r["seconds"] for r in rows if r["workers"] == 1])["median"]
    return [{"workers": n, "seconds": spread([r["seconds"] for r in rows if r["workers"] == n]),
             "speedup": base / spread([r["seconds"] for r in rows if r["workers"] == n])["median"],
             "broken_rules": sum(r["broken_rules"] for r in rows if r["workers"] == n)} for n in (1, 2, 4, 8)]


def failover(dep):
    """Kill workers in the middle of their work. Kubernetes starts new ones, RabbitMQ delivers unfinished messages again."""
    rows = []
    for repeat in range(REPEATS):
        for options in ((), ("idempotency",)):
            ids = backlog(dep, FAILOVER_ORDERS, options)
            scale("worker", WORKERS)
            killed, done = 0, threading.Event()

            def chaos():
                nonlocal killed
                while not done.wait(2):
                    alive = pods("worker")
                    if alive:
                        kubectl("delete", "pod", alive[killed % len(alive)], "--grace-period=0", "--force", "--wait=false")
                        killed += 1
            t = threading.Thread(target=chaos)
            t.start()
            try:
                s = drain(dep, ids)
            finally:
                done.set()
                t.join()
            time.sleep(3)
            b = broken(dep)
            rows.append({"repeat": repeat, "idempotency": bool(options), "seconds": s, "killed_pods": killed, "completed": completed(dep),
                         "double_charges": b.get("charged_once", 0), "other_broken_rules": sum(b.values()) - b.get("charged_once", 0)})
            print("failover", rows[-1], flush=True)
    write_csv("e9_failover", rows)
    return [{"idempotency": i, "runs": REPEATS, "orders": FAILOVER_ORDERS * REPEATS,
             "completed": sum(r["completed"] for r in rows if r["idempotency"] == i),
             "killed_pods": sum(r["killed_pods"] for r in rows if r["idempotency"] == i),
             "double_charges": sum(r["double_charges"] for r in rows if r["idempotency"] == i),
             "other_broken_rules": sum(r["other_broken_rules"] for r in rows if r["idempotency"] == i),
             "seconds": spread([r["seconds"] for r in rows if r["idempotency"] == i])} for i in (False, True)]


def autoscaling(dep, seconds=100):
    """Constant heavy load on the API. The autoscaler adds pods when their processors are busy."""
    dep.reset()
    dep.set_options(())
    dep.backend.ledger.new_account()
    scale("worker", WORKERS)  # they need database connections too
    kubectl("rollout", "restart", "deployment/api")
    kubectl("rollout", "status", "deployment/api", "--timeout=120s")
    # The old pod must be gone, otherwise the first requests still reach it while it shuts down
    wait_for(lambda: len(json.loads(kubectl("get", "pods", "-l", "app=api", "-o", "json"))["items"]) == 1, 60, "one API pod", every=0.5)
    time.sleep(2)
    url, stop, lock, times, errors = "http://127.0.0.1:47300", threading.Event(), threading.Lock(), [], []
    t0 = time.monotonic()

    def client(c):
        i = 0
        while not stop.is_set():
            t = time.monotonic()
            try:
                call("POST", f"{url}/requests/sensor_reading", {"box_id": f"B-{c}", "n": i, "temp_dc": 40})
                with lock:
                    times.append((t - t0, time.monotonic() - t))
            except Exception as e:
                errors.append((t - t0, f"{type(e).__name__}: {e}"[:120]))
            i += 1
            if i % 20 == 0:  # new connections let the service spread the load over new pods
                from medroute import http
                for conn in http._local.__dict__.get("pool", {}).values():
                    conn.close()
                http._local.__dict__["pool"] = {}
    threads = [threading.Thread(target=client, args=(c,)) for c in range(24)]
    [t.start() for t in threads]
    track, peak = [], []
    pg = dep.backend.pg["orders"].conn
    limit = int(pg.execute("select current_setting('max_connections') as n").fetchone()["n"])
    while time.monotonic() - t0 < seconds:
        peak.append(pg.execute("select count(*) as n from pg_stat_activity where backend_type = 'client backend'").fetchone()["n"])
        track.append((time.monotonic() - t0, len(pods("api"))))
        time.sleep(1)
    stop.set()
    [t.join() for t in threads]
    rows = []
    for start in range(0, seconds, 10):
        lat = [d for s, d in times if start <= s < start + 10]
        n = [p for s, p in track if start <= s < start + 10]
        rows.append({"second": start + 10, "pods": max(n) if n else track[-1][1], "requests_per_second": len(lat) / 10,
                     "errors": sum(start <= s < start + 10 for s, _ in errors),
                     "median_ms": 1000 * sorted(lat)[len(lat) // 2] if lat else None})
        print("autoscaling", rows[-1], flush=True)
    write_csv("e9_autoscaling", rows)
    return {"rows": rows, "errors": len(errors), "first_errors": errors[:3], "last_errors": errors[-2:], "requests": len(times), "clients": len(threads),
            "database_connections": max(peak), "database_limit": limit}


def main():
    from .common import PARTS
    only = sys.argv[1:]  # for example "autoscaling": repeat one part and keep the other results
    dep = PrivateDeployment()
    dep.guard()
    deploy(dep)
    print("The app runs on Kubernetes", flush=True)
    out = json.loads((PARTS / "e9.json").read_text()) if only else {}
    out |= {"step_seconds": STEP_SECONDS, "orders": SCALING_ORDERS, "repeats": REPEATS}
    for name, part in (("scaling", scaling), ("failover", failover), ("autoscaling", autoscaling)):
        if not only or name in only:
            out[name] = part(dep)
    save_part("e9", out)


if __name__ == "__main__":
    main()
