"""Event recorder: an observer outside the app that numbers every committed write during live traffic.

A write is recorded just after it was committed, so two writes to different stores that happen within a
few milliseconds of each other can be recorded in the opposite order. This is a known limit of LIVE mode.
"""
import threading
import time

from fastapi import FastAPI, HTTPException

app = FastAPI(title="SplitRestore event recorder")
lock = threading.Lock()
runs = {}
options = {}  # deployment -> protections the app switches on when it starts


def vtime(run):
    """Uses the monotonic clock: the wall clock of a virtual machine can jump backwards."""
    return int((time.monotonic() - run["started"]) * 1000 * run["speed"])


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/options/{name}")
def get_options(name: str):
    return {"options": options.get(name, [])}


@app.post("/options/{name}")
def set_options(name: str, body: dict):
    options[name] = sorted(body["options"])
    return {"options": options[name]}


@app.post("/runs/{name}/start")
def start(name: str, body: dict):
    with lock:
        runs[name] = {"started": time.monotonic(), "speed": body.get("speed", 1), "meta": body.get("meta", {}),
                      "active": True, "events": [], "marks": []}
    return {"ok": True}


@app.post("/runs/{name}/events")
def add(name: str, events: list[dict]):
    """Writes of one transaction arrive in one list, so no backup mark can fall between them."""
    with lock:
        run = runs.get(name)
        if not run or not run["active"]:
            return {"recorded": False}
        now = vtime(run)
        run["events"] += [{**e, "vtime": now, "together": i > 0} for i, e in enumerate(events)]
        return {"recorded": True, "seq": len(run["events"])}


@app.post("/runs/{name}/marks")
def mark(name: str, m: dict):
    """Marks when something that is not a write happened, such as the start of a backup."""
    with lock:
        run = runs.get(name)
        if not run:
            raise HTTPException(404, "No run")
        run["marks"].append({**m, "vtime": vtime(run), "seq": len(run["events"])})
        return run["marks"][-1]


@app.post("/runs/{name}/stop")
def stop(name: str):
    with lock:
        if name in runs:
            runs[name]["active"] = False
    return {"ok": True}


@app.get("/runs/{name}")
def get(name: str, summary: bool = False):
    with lock:
        run = runs.get(name)
        if not run:
            raise HTTPException(404, "No run")
        out = {k: run[k] for k in ("speed", "meta", "active", "marks")} | {"now": vtime(run), "count": len(run["events"])}
        if summary:
            stores = {}
            for e in run["events"]:
                stores[e["store"]] = stores.get(e["store"], 0) + 1
            return out | {"writes": stores}
        return out | {"events": list(run["events"])}
