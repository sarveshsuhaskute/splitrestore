"""PRIVATE style app: `python -m medroute.service api|worker`.

A tiny supervisor keeps the app process running, so a restart is a real process restart.
"""
import json
import os
import signal
import subprocess
import sys
import threading
import time
import uuid

BOOT = uuid.uuid4().hex[:8]
LIVE_SECONDS = 120  # longer than any time-out of a store, so that a store that is down never counts as a hanging worker


def supervise(role):
    while True:
        subprocess.run([sys.executable, "-m", "medroute.service", role, "--child"])
        time.sleep(0.1)


def admin(state, method, path):
    """Shared control endpoints: status, halt and restart."""
    if (method, path) == ("GET", "/status"):
        return {**state, "boot": BOOT}
    if (method, path) == ("GET", "/ready"):  # for Kubernetes: 404 until the worker is connected to its queue
        return {"ready": True} if state.get("connected") else None
    if (method, path) == ("GET", "/live"):  # for Kubernetes: 404 when the work loop has not moved for a long time
        return {"live": True} if time.monotonic() - state.get("beat", time.monotonic()) < LIVE_SECONDS else None
    if method == "POST" and os.environ.get("SR_ADMIN") == "off":  # on Kubernetes the cluster stops and starts the app
        return None
    if (method, path) == ("POST", "/halt"):
        state["halted"] = True
        return {"ok": True}
    if (method, path) == ("POST", "/restart"):
        threading.Timer(0.2, lambda: os._exit(0)).start()
        return {"boot": BOOT}
    return None


def start_metrics():
    """Numbers for Prometheus on their own port, so that customers cannot read them. Off unless a port is set."""
    from prometheus_client import Counter, Histogram, start_http_server
    port = os.environ.get("SR_METRICS_PORT")
    if port:
        start_http_server(int(port))
    slow = (.005, .01, .025, .05, .1, .25, .5, 1, 2.5, 5, 10, 30)
    return {
        "requests": Counter("medroute_http_requests_total", "Customer requests", ["kind", "code"]),
        "latency": Histogram("medroute_http_request_duration_seconds", "Time to answer a customer request", ["kind"], buckets=slow),
        "jobs": Counter("medroute_jobs_total", "Queue jobs by result", ["type", "result"]),
        "job_time": Histogram("medroute_job_duration_seconds", "Time to finish one queue job", ["type"], buckets=slow)}


def finish_then_exit(state, seconds=20):
    """Kubernetes sends SIGTERM before it removes a pod: take no new job, finish the current one, then leave."""
    def leave(*_):
        state["halted"] = True

        def wait():
            end = time.monotonic() + seconds
            while state["connected"] and time.monotonic() < end:
                time.sleep(0.05)
            os._exit(0)
        threading.Thread(target=wait, daemon=True).start()
    signal.signal(signal.SIGTERM, leave)


def serve_admin(state):
    """The worker has no customers, so a standard-library server is enough and starts much faster."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def reply(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            out = admin(state, self.command, self.path)
            data = json.dumps(out or {"error": "not found"}).encode()
            self.send_response(200 if out else 404)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_GET = do_POST = reply

        def log_message(self, *a):
            pass

    ThreadingHTTPServer(("0.0.0.0", 8000), Handler).serve_forever()


def run_api():
    import asyncio
    from concurrent.futures import ThreadPoolExecutor

    import uvicorn
    from fastapi import FastAPI, HTTPException

    from . import handlers
    from .selfhosted import ctx_from_env
    state, stats = {"role": "api", "halted": False, "requests": 0}, start_metrics()
    for kind in handlers.REQUESTS:  # start at zero, so that Prometheus sees the first error as an increase
        for code in ("200", "500"):
            stats["requests"].labels(kind, code)
    app, ctx = FastAPI(title="MedRoute private API"), ctx_from_env()
    app.get("/status")(lambda: admin(state, "GET", "/status"))
    app.get("/live")(lambda: admin(state, "GET", "/live"))
    if os.environ.get("SR_ADMIN") != "off":
        app.post("/halt")(lambda: admin(state, "POST", "/halt"))
        app.post("/restart")(lambda: admin(state, "POST", "/restart"))

    # Each thread keeps its own connections and opens them before the first customer arrives.
    threads = int(os.environ.get("SR_API_THREADS", 12))
    pool = ThreadPoolExecutor(threads, initializer=ctx.b.connect)

    @app.get("/ready")
    async def ready():
        """Ready once this process has reached its stores. It stays ready if a shared store fails later: then every
        pod would leave the service at the same time, and one broken store would become a complete outage."""
        if not state.get("connected"):
            try:
                await asyncio.get_running_loop().run_in_executor(pool, ctx.b.check)
            except Exception as e:
                raise HTTPException(503, f"{type(e).__name__}: {e}"[:200])
            state["connected"] = True
        return {"ready": True}

    @app.post("/requests/{kind}")
    async def request(kind: str, body: dict):
        if state["halted"]:
            raise HTTPException(503, "The app is stopped")
        t, code = time.perf_counter(), "500"
        try:
            await asyncio.get_running_loop().run_in_executor(
                pool, lambda: handlers.run(handlers.REQUESTS[kind](ctx, body)))
            code = "200"
        finally:
            if kind in handlers.REQUESTS:  # an unknown name must not create a new time series
                stats["requests"].labels(kind, code).inc()
                stats["latency"].labels(kind).observe(time.perf_counter() - t)
        state["requests"] += 1
        return {"ok": True}

    barrier = threading.Barrier(threads + 1)
    for _ in range(threads):
        pool.submit(barrier.wait)
    barrier.wait()  # all threads are connected
    if "outbox" in ctx.options:
        try:
            state["queued_again"] = handlers.relay(ctx)
        except Exception as e:  # the stores do not exist yet
            state["last_error"] = f"{type(e).__name__}: {e}"[:200]
    uvicorn.run(app, host="0.0.0.0", port=8000, log_level="warning")


def slowly(gen, seconds=float(os.environ.get("SR_STEP_SECONDS", 0))):
    """Waits after every write if asked to, like a slow payment company would. Used only by the scaling experiment."""
    while True:
        try:
            next(gen)
        except StopIteration:
            return
        time.sleep(seconds)
        yield


def run_worker():
    from . import handlers
    from .selfhosted import QUEUE, ctx_from_env, rabbit
    from .clients import env
    state = {"role": "worker", "halted": False, "connected": False, "in_flight": 0, "processed": 0, "failed": 0,
             "beat": time.monotonic()}
    stats = start_metrics()
    for kind in handlers.MESSAGES:
        for result in ("ok", "failed"):
            stats["jobs"].labels(kind, result)
    if os.environ.get("SR_ADMIN") == "off":
        finish_then_exit(state)

    def consume():
        pause, ctx = 0.2, None
        while ctx is None:
            try:
                ctx = ctx_from_env()
            except (OSError, RuntimeError):
                time.sleep(0.5)
        while True:
            state["beat"], job = time.monotonic(), None
            if state["halted"]:
                state["connected"] = False
                time.sleep(0.05)
                continue
            conn = None
            try:
                conn = rabbit(env("SR_RABBIT_URL"))
                ch = conn.channel()
                ch.basic_qos(prefetch_count=1)
                ch.queue_declare(QUEUE, passive=True)
                state["connected"], pause = True, 0.2
                for method, _, body in ch.consume(QUEUE, inactivity_timeout=0.05):
                    state["beat"] = time.monotonic()
                    if method:
                        state["in_flight"] = 1
                        m = json.loads(body)
                        job, t = m["body"]["type"], time.perf_counter()
                        handlers.run(slowly(handlers.on_message(ctx, m["body"])))
                        ctx.ack(m["key"])
                        ch.basic_ack(method.delivery_tag)
                        stats["jobs"].labels(job, "ok").inc()
                        stats["job_time"].labels(job).observe(time.perf_counter() - t)
                        state["processed"], job = state["processed"] + 1, None
                        state["in_flight"] = 0
                    if state["halted"]:
                        break
            except Exception as e:  # a store is down: unacknowledged messages go back to the queue
                state["failed"] += 1
                if job:  # it broke in the middle of a job, not while waiting for one
                    stats["jobs"].labels(job, "failed").inc()
                state["last_error"] = f"{type(e).__name__}: {e}"[:200]
                time.sleep(pause)
                pause = min(pause * 2, 5)  # do not hammer a broker that is down
            finally:
                state["in_flight"], state["connected"] = 0, False
                try:
                    conn and conn.close()
                except Exception:
                    pass

    threading.Thread(target=consume, daemon=True).start()
    serve_admin(state)


if __name__ == "__main__":
    role = sys.argv[1]
    if "--child" not in sys.argv:
        supervise(role)
    {"api": run_api, "worker": run_worker}[role]()
