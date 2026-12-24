"""Control service: the dashboard's API. Every number it returns comes from an engine run or a results file."""
import json
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from medroute.context import OPTIONS
from medroute.http import call

from . import deployments, incident, sla
from .config import ROOT, rules_file, settings
from .damage import CATEGORIES
from .eventlog import clock
from .explain import Explainer
from .fast_engine import FastEngine
from .live import LiveRun
from .plan import BackupPlan
from .schedule import Bench, Schedule, baselines
from .search.methods import METHODS
from .search.space import Space, slot
from .traffic import simulate

app = FastAPI(title="SplitRestore control API")
PROFILES = tuple(settings()["traffic"])
RESULTS = ROOT / "results" / "summary.json"


class PlanIn(BaseModel):
    orders: int = Field(ge=0)
    files: int = Field(ge=0)
    sensors: int = Field(ge=0)
    queue: int | None = Field(None, ge=0)
    pause_ms: int = Field(0, ge=0)
    repair: bool = False


class RunIn(BaseModel):
    seed: int = Field(1, ge=0, le=99_999)
    profile: str = "normal"
    protections: list[str] = []

    @field_validator("protections")
    @classmethod
    def known(cls, v):
        if set(v) - set(OPTIONS):
            raise ValueError(f"Unknown protection, use {', '.join(OPTIONS)}")
        return sorted(set(v))


class EvaluateIn(RunIn):
    plan: PlanIn


class SearchIn(RunIn):
    objective: str = "torn"
    budget: int = Field(200, ge=10, le=1000)


@lru_cache(16)
def engine(seed, profile, protections=()):
    if profile not in PROFILES:
        raise HTTPException(422, f"Unknown traffic profile {profile!r}")
    return FastEngine(simulate(seed, profile, protections))


def outcome_json(fe, out, limit=400):
    items = Explainer(fe.log, fe.truth).explain_all(out)
    main = [x for x in items if not x["rule"].startswith("lost_")]
    lost = [x for x in items if x["rule"].startswith("lost_")]
    by_rule = {}
    for x in items:
        by_rule.setdefault(x["title"], {"count": 0, "severity": x["severity"]})["count"] += 1
    return {"counts": out.damage.counts, "scores": out.damage.scores, "total": out.damage.total,
            "count": out.damage.count, "broken_rules": len(out.damage.broken_rules), "lost_records": out.damage.lost_records,
            "problems": main[:limit], "lost": lost[:limit], "by_rule": by_rule, "repairs": out.repairs,
            "customers": sorted({x["customer"] for x in main if x["customer"]}),
            "times": {s: clock(t) for s, t in out.plan.times.items()}}


@app.get("/api/health")
def health():
    return {"ok": True}


@app.get("/api/config")
def config():
    return {"rules": [{k: r[k] for k in ("id", "title", "category", "severity")} for r in rules_file()["rules"]],
            "lost": rules_file()["lost"], "profiles": PROFILES, "settings": settings()}


# ---------------------------------------------------------------- live status
_deps, _dep_lock = {}, threading.Lock()


def dep(name):
    if name not in ("public", "private"):
        raise HTTPException(404, "Unknown deployment")
    with _dep_lock:
        if name not in _deps:
            _deps[name] = deployments.get(name)
        return _deps[name]


@app.get("/api/overview")
def overview():
    with ThreadPoolExecutor(2) as ex:
        a, b = ex.map(lambda n: dep(n).health(), ("public", "private"))
    return {"public": a, "private": b, "checked_at": time.time()}


# ---------------------------------------------------------------- fast engine
@app.get("/api/runs/{profile}/{seed}")
def run_log(profile: str, seed: int, protections: str = ""):
    names = tuple(sorted(p for p in protections.split(",") if p))
    if set(names) - set(OPTIONS):
        raise HTTPException(422, "Unknown protection")
    fe = engine(seed, profile, names)
    lo, hi = slot(fe.log)
    return {"seed": seed, "profile": profile, "end": fe.log.end, "slot": [lo, hi], "events": [
        [e.vtime, e.store, e.event, bool(e.value and e.value.get("temp_dc", 0) > 80)] for e in fe.log.events
        if e.store in ("orders", "files", "sensors", "queue")],
        "no_disaster_problems": fe.no_disaster().count, "start_clock": clock(0)}


@app.post("/api/evaluate")
def evaluate(body: EvaluateIn):
    fe = engine(body.seed, body.profile, tuple(body.protections))
    plan = BackupPlan(**body.plan.model_dump())
    t = time.perf_counter()
    out = fe.evaluate(plan)
    ms = (time.perf_counter() - t) * 1000
    return {**outcome_json(fe, out), "engine_ms": ms, "sla": sla.measure(fe.log, plan)}


@app.post("/api/model/predict")
def predict(body: EvaluateIn):
    """The risk model: an estimate, returned next to the truth so that nobody mistakes one for the other."""
    from . import model
    fe = engine(body.seed, body.profile)
    plan = BackupPlan(**body.plan.model_dump())
    if plan.repair or plan.queue is not None or body.protections:
        raise HTTPException(422, "The model was trained only without repair, queue backup and protections")
    try:
        m = model.load_model()
    except FileNotFoundError as e:
        raise HTTPException(503, str(e))
    p = m.predict(model.features(fe.log, [plan]))
    return {"predicted": {c: float(v[0]) for c, v in p.items()}, "predicted_total": float(sum(v[0] for v in p.values())),
            "actual_total": fe.evaluate(plan).damage.total}


# ---------------------------------------------------------------- search jobs
jobs = {}


@app.post("/api/search")
def start_search(body: SearchIn):
    if body.objective not in ("torn", "total"):
        raise HTTPException(422, "Unknown objective")
    log = engine(body.seed, body.profile).log
    names = [n for n in METHODS if n != "exhaustive"] + (["exhaustive"] if body.profile == "small" else [])
    job = {"id": uuid.uuid4().hex[:8], "status": "running", "methods": {}, "waiting": names, "error": None, **body.model_dump()}
    jobs[job["id"]] = job
    while len(jobs) > 20:
        jobs.pop(next(iter(jobs)))

    def work():
        try:
            space, fe = Space(log), FastEngine(log)
            for n in names:
                t = time.perf_counter()
                r = METHODS[n](space, body.objective, budget=body.budget, seed=body.seed, engine=fe)
                out = fe.evaluate(r.plan)
                job["methods"][n] = {"score": r.score, "evaluations": r.evaluations, "seconds": time.perf_counter() - t,
                                     "history": r.history if n != "exhaustive" else [], "plan": r.plan.to_dict(),
                                     "times": {s: clock(v) for s, v in r.plan.times.items()}, "gap_s": r.plan.gap_ms / 1000,
                                     "counts": out.damage.counts, "scores": out.damage.scores}
                job["waiting"] = [x for x in names if x not in job["methods"]]
            job["status"] = "done"
        except Exception as e:
            job["status"], job["error"] = "failed", f"{type(e).__name__}: {e}"
    threading.Thread(target=work, daemon=True).start()
    return {"id": job["id"]}


@app.get("/api/search/{job_id}")
def get_search(job_id: str):
    if job_id not in jobs:
        raise HTTPException(404, "This search no longer exists")
    return jobs[job_id]


# ---------------------------------------------------------------- safer plan and experiment results
def results():
    if not RESULTS.exists():
        raise HTTPException(404, "No experiment results yet. Run `make experiments`.")
    return json.loads(RESULTS.read_text())


@app.get("/api/results")
def get_results():
    return results()


@app.post("/api/safer")
def safer(body: RunIn):
    """The usual schedule and the recommended one on a run of the user's choice."""
    d = results()["e3"]["recommended"]
    rec = Schedule(tuple(d["order"]), d["step_s"], d["pause_s"], d["repair"], d["queue"])
    fe = engine(body.seed, body.profile)
    start = slot(fe.log)[0] + int(min(slot(fe.log)[1] - slot(fe.log)[0], 600_000) / 3)
    out = {}
    for name, s in (("before", baselines()["Files first, orders last"]), ("after", rec)):
        o = fe.evaluate(s.plan(start))
        out[name] = {"schedule": s.to_dict(), "plan": o.plan.to_dict(), **outcome_json(fe, o),
                     "delayed_writes": Bench.delayed(fe.log, s, start)}
    return out


# ---------------------------------------------------------------- disaster demo
STAGES = ("idle", "traffic", "backed_up", "wiped", "restored", "revealed")
NEXT = {"start": ("idle", "revealed", "failed", "traffic", "backed_up", "wiped", "restored"), "backup": ("traffic",),
        "wipe": ("backed_up",), "restore": ("wiped",), "reveal": ("restored",)}
demos, demo_lock = {}, threading.Lock()


class DemoIn(RunIn):
    seed: int = Field(7, ge=0, le=99_999)
    speed: float = Field(20, ge=1, le=60)
    order: list[str] = ["files", "sensors", "orders"]
    step_s: float = Field(60, ge=0, le=300)
    repair: bool = False


class Demo:
    def __init__(self, name):
        self.name, self.stage, self.busy, self.error = name, "idle", None, None
        self.messages, self.run, self.result = [], None, None

    def say(self, text):
        self.messages.append({"at": time.time(), "text": text})

    def state(self):
        out = {"deployment": self.name, "stage": self.stage, "busy": self.busy, "error": self.error,
               "messages": self.messages[-30:], "result": self.result}
        r = self.run
        if r:
            out |= {"sent": r.sent, "requests": r.total, "traffic_running": r.traffic_running, "request_errors": len(r.errors),
                    "backups": r.backup_info, "times": r.times, "clock": clock(r.vnow()) if hasattr(r, "t0") and self.stage in ("traffic", "backed_up") else None}
        return out

    # Each step runs in the background. The page polls the state.
    def start(self, b):
        if self.run and self.run.traffic_running:
            self.run._stop.set()
            self.run._thread.join()
        self.messages, self.result = [], None
        self.run = LiveRun(dep(self.name), b.seed, b.profile, b.speed, b.protections)
        self.say("Emptying the stores and starting a fresh app")
        self.run.prepare()
        if b.protections:
            self.say("Protections of the app: " + ", ".join(b.protections))
        self.run.start_traffic()
        self.say(f"Customers and sensors are active ({self.run.total} requests planned)")
        return "traffic"

    def backup(self, b):
        self.run.backup(b.order, b.step_s, on_step=lambda s: self.say(f"Backing up {s} while customers keep ordering"))
        self.say("Backup round finished. All jobs report success. The queue is not backed up.")
        return "backed_up"

    def wipe(self, b):
        self.say("Disaster: traffic stops")
        self.run.stop_traffic()
        self.run.wipe()
        self.say("Orders, files, sensors and queue are destroyed. The payment company is not affected.")
        return "wiped"

    def restore(self, b):
        self.run.restore(b.repair)
        self.say(f"Every store is restored and the app is idle after {self.run.times['recovery']:.1f} s")
        if b.repair:
            self.say(f"The repair step made {len(self.run.repairs)} corrections")
        return "restored"

    def reveal(self, b):
        r = self.run
        out = r.reveal()
        self.result = {**outcome_json(r.engine, out), "comparison": r.comparison,
                       "sla": sla.measure(r.log, r.plan, r.times["recovery"]), "control_run_problems": r.engine.no_disaster().count}
        self.say(f"{len(out.damage.broken_rules)} broken rules found behind green lights")
        r.cleanup()
        return "revealed"


@app.get("/api/demo/{name}")
def demo_state(name: str):
    dep(name)
    return demos.setdefault(name, Demo(name)).state()


@app.post("/api/demo/{name}/{step}")
def demo_step(name: str, step: str, body: DemoIn):
    dep(name)
    if step not in NEXT:
        raise HTTPException(404, "Unknown step")
    if body.profile not in PROFILES or sorted(body.order) != ["files", "orders", "sensors"]:
        raise HTTPException(422, "Unknown traffic profile or incomplete backup order")
    with demo_lock:
        d = demos.setdefault(name, Demo(name))
        if d.busy:
            raise HTTPException(409, f"Still busy with: {d.busy}")
        if d.stage not in NEXT[step]:
            raise HTTPException(409, f"'{step}' is not possible in stage '{d.stage}'")
        d.busy, d.error = step, None

    def work():
        try:
            d.stage = getattr(d, step)(body)
        except Exception as e:
            d.error, d.stage = f"{type(e).__name__}: {e}"[:400], "failed"
            d.say(f"Step '{step}' failed")
        finally:
            d.busy = None
    threading.Thread(target=work, daemon=True).start()
    return d.state()


# ---------------------------------------------------------------- incident report
def _demo_report(name):
    d = demos.get(name)
    if not d or d.stage != "revealed":
        raise HTTPException(404, "Finish the disaster demo on this deployment first")
    r = d.run
    items = Explainer(r.log, r.engine.truth).explain_all(r.real)
    return incident.build(r.log, r.real, items, d.result["sla"], f"{name} deployment", r.times)


def _reply(report, fmt):
    if fmt == "md":
        return PlainTextResponse(incident.to_markdown(report), media_type="text/markdown",
                                 headers={"Content-Disposition": 'attachment; filename="incident-report.md"'})
    return report


@app.get("/api/incident/demo/{name}")
def incident_demo(name: str, format: str = "json"):
    return _reply(_demo_report(name), format)


@app.post("/api/incident")
def incident_fast(body: EvaluateIn, format: str = "json"):
    fe = engine(body.seed, body.profile, tuple(body.protections))
    plan = BackupPlan(**body.plan.model_dump())
    out = fe.evaluate(plan)
    items = Explainer(fe.log, fe.truth).explain_all(out)
    return _reply(incident.build(fe.log, out, items, sla.measure(fe.log, plan), "simulated run (fast engine)"), format)


# ---------------------------------------------------------------- dashboard files
DIST = ROOT / "dashboard" / "dist"
if (ROOT / "results").exists():
    app.mount("/results", StaticFiles(directory=ROOT / "results"), name="results")
if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}")
    def page(path: str):
        if path.startswith("api/"):
            raise HTTPException(404, "Unknown address")
        return FileResponse(DIST / "index.html")
