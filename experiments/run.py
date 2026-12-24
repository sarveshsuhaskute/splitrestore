"""Experiments E1 to E6.  python -m experiments.run e1 e2 e3 e6 | e4-public | e4-private | live-public | live-private

Each part writes its raw rows to results/raw and its aggregate to results/parts. Nothing is typed in by hand.
"""
import itertools
import os
import random
import statistics
import sys
import time
from collections import defaultdict

from splitrestore.damage import CATEGORIES
from splitrestore.fast_engine import FastEngine
from splitrestore.plan import BACKED_UP, BackupPlan
from splitrestore.schedule import Bench, Schedule, baselines, pause_curve, recommend
from splitrestore.search.methods import ai_guided, exhaustive, guided, random_search
from splitrestore.search.space import Space, slot
from splitrestore.traffic import simulate

from .common import RAW, SEEDS, WEIGHTS, pmap, read_csv, save_part, spread, weighted, write_csv

LIVE_SPEED = 40  # heavy traffic, so that customers really write while a backup runs
GAPS = [0, 15, 30, 60, 90, 120, 180, 240, 300]


# ---------------------------------------------------------------- E1
def e1_seed(args):
    """All backups finish at the same moment; the first one started `gap` earlier. This keeps the age of the newest
    backup constant, so any increase is caused by the gap."""
    seed, profile, weights = args
    log = simulate(seed, profile)
    fe, rng, rows = FastEngine(log, weighted(weights)), random.Random(f"e1:{seed}"), []
    lo, hi = slot(log)
    finishes = [rng.uniform(lo, hi) for _ in range(4)]
    for gap, order in itertools.product(GAPS, itertools.permutations(BACKED_UP)):
        ds = []
        for f in finishes:
            t = {s: int(f - gap * 1000 * (1 - i / 2)) for i, s in enumerate(order)}
            ds.append(fe.evaluate(BackupPlan(**t)).damage)
        row = {"seed": seed, "profile": profile, "weights": weights, "gap_s": gap, "order": ">".join(order)}
        for c in CATEGORIES:
            row[c] = sum(d.scores[c] for d in ds) / len(ds)
            row[f"{c}_count"] = sum(d.counts[c] for d in ds) / len(ds)
        row["total"] = sum(row[c] for c in CATEGORIES)
        rows.append(row)
    return rows


def e1_table(rows):
    by = defaultdict(lambda: defaultdict(list))
    for r in rows:
        by[r["gap_s"]][r["seed"]].append(r)
    out = []
    for gap, seeds in sorted(by.items()):
        per_seed = {k: [sum(r[k] for r in rs) / len(rs) for rs in seeds.values()] for k in (*CATEGORIES, "total", "torn_count")}
        out.append({"gap_s": gap, **{k: spread(v) for k, v in per_seed.items()}})
    return out


def e1():
    rows = [r for part in pmap(e1_seed, [(s, "normal", "default") for s in SEEDS["e1"]]) for r in part]
    write_csv("e1_gap", rows)
    orders = {o: [{"gap_s": g, **spread([r["torn"] for r in rows if r["order"] == o and r["gap_s"] == g])} for g in GAPS]
              for o in sorted({r["order"] for r in rows})}
    save_part("e1", {"seeds": len(SEEDS["e1"]), "by_gap": e1_table(rows), "torn_by_order": orders})


# ---------------------------------------------------------------- E2
E2_BUDGET = {"small": 200, "normal": 400}
E2_METHODS = {"random": random_search, "guided": guided, "ai": ai_guided,
              "ai_rank_only": lambda *a, **k: ai_guided(*a, refine=False, **k)}


def e2_seed(args):
    seed, profile, objective = args
    space = Space(simulate(seed, profile))
    results, rows = {}, []
    for name, f in E2_METHODS.items():
        t = time.perf_counter()
        results[name] = (f(space, objective, budget=E2_BUDGET[profile], seed=seed), time.perf_counter() - t)
    if profile == "small":
        ex = exhaustive(space, objective)
        best, size = ex.score, ex.evaluations
    else:  # too many plans to test all: compare with the best plan that any method found
        best, size = max(r.score for r, _ in results.values()), ""
    for name, (r, took) in results.items():
        assert r.score <= best
        h = r.history + [r.score] * (E2_BUDGET[profile] - len(r.history))
        for i, v in enumerate(h, 1):
            rows.append({"seed": seed, "profile": profile, "objective": objective, "method": name, "tests": i,
                         "best_score": v, "optimum": best, "share": v / best if best else 1.0, "plans_in_space": size,
                         "seconds": took, "gap_s": r.plan.gap_ms / 1000})
    return rows


def e2():
    jobs = [(s, p, o) for p, o in (("small", "torn"), ("small", "total"), ("normal", "torn")) for s in SEEDS["e2"]]
    rows = [r for part in pmap(e2_seed, jobs) for r in part]
    write_csv("e2_search", rows)
    out = {}
    for profile, objective in (("small", "torn"), ("small", "total"), ("normal", "torn")):
        sel = [r for r in rows if r["profile"] == profile and r["objective"] == objective]
        methods = {}
        for m in E2_METHODS:
            runs = defaultdict(list)
            for r in (r for r in sel if r["method"] == m):
                runs[r["seed"]].append(r)
            n = E2_BUDGET[profile]
            curve = [spread([runs[s][i]["share"] for s in runs]) for i in range(n)]
            need = {}
            for goal in (0.95, 1.0):
                hits = [next((r["tests"] for r in rs if r["share"] >= goal - 1e-9), None) for rs in runs.values()]
                ok = [h for h in hits if h]
                # Runs that never got there count as "more tests than the budget"
                need[str(goal)] = {"reached": len(ok), "runs": len(hits),
                                   "median_tests_all_runs": statistics.median(h or n + 1 for h in hits)}
            methods[m] = {"median": [c["median"] for c in curve], "q1": [c["q1"] for c in curve],
                          "q3": [c["q3"] for c in curve], "mean": [c["mean"] for c in curve], "tests_needed": need,
                          "final_share": curve[-1], "seconds": spread([rs[0]["seconds"] for rs in runs.values()])}
        sizes = [r["plans_in_space"] for r in sel if r["method"] == "random" and r["tests"] == 1]
        out[f"{profile}_{objective}"] = {"budget": E2_BUDGET[profile], "methods": methods, "runs": len(runs),
                                         "plans_in_space": spread(sizes) if sizes[0] != "" else None}
    save_part("e2", out)


# ---------------------------------------------------------------- E3
def e3_bench(args):
    """Rows of all candidate schedules for one tuning seed (parallel over seeds)."""
    kind, seed, scheds = args
    b = Bench([seed], "normal", 3)
    return [(i, b.rows(s)[0]) for i, s in enumerate(scheds)]


class CachedBench:
    """A Bench whose rows were computed in parallel."""

    def __init__(self, seeds, scheds):
        self.scheds, self.data = scheds, defaultdict(list)
        for part in pmap(e3_bench, [("", s, scheds) for s in seeds]):
            for i, row in part:
                self.data[scheds[i]].append(row)

    def rows(self, s):
        return self.data[s]

    summary = Bench.summary


def e3():
    from dataclasses import replace

    from splitrestore.config import settings
    from splitrestore.schedule import candidates
    cands = list(candidates())
    tune = CachedBench(SEEDS["tune"], cands)
    pick, table = recommend(tune)
    write_csv("e3_candidates", table)
    # The best plan that needs neither a repair step nor new software, for organisations that cannot repair
    no_repair = min((r for r in table if not r["repair"]), key=lambda r: (r["broken_mean"], r["pause_s"]))
    plain = Schedule(tuple(no_repair["order"]), no_repair["step_s"], no_repair["pause_s"], False, no_repair["queue"])

    named = {**baselines(), "Random order, one after another": None, "Best without repair": plain, "Recommended": pick}
    pauses = settings()["schedule"]["pause_options_seconds"]
    d = settings()["schedule"]["store_backup_seconds"]
    base = Schedule(("files", "orders", "sensors"), d)
    curve = [replace(base, pause_s=p, repair=r) for p in pauses for r in (False, True)]
    perms = [Schedule(o, d) for o in itertools.permutations(BACKED_UP)]
    todo = list(dict.fromkeys([*(s for s in named.values() if s), *curve, *perms]))
    unseen = CachedBench(SEEDS["unseen"], todo)

    raw, rows = [], []
    for name, s in named.items():
        if s is None:  # an average over all six orders
            per = [unseen.rows(p) for p in perms]
            data = [{k: sum(p[i][k] for p in per) / 6 for k in per[0][i]} for i in range(len(per[0]))]
        else:
            data = unseen.rows(s)
        raw += [{"schedule": name, **r} for r in data]
        rows.append({"name": name, "details": s.name if s else "average over all six orders, 60 s apart",
                     **{k: spread([r[k] for r in data]) for k in ("broken", "broken_count", "no_prescription_count", "total", *CATEGORIES,
                                                                   *(f"{c}_count" for c in CATEGORIES), "delayed_writes")}})
    write_csv("e3_unseen", raw)
    crow = []
    for s in curve:
        r = unseen.rows(s)
        crow.append({"pause_s": s.pause_s, "repair": s.repair,
                     **{k: spread([x[k] for x in r]) for k in ("broken", "no_prescription_count", "torn", "external", "unfinished", "lost", "total", "delayed_writes")}})
    write_csv("e3_pause", [{"pause_s": c["pause_s"], "repair": c["repair"], **{f"{k}_{m}": c[k][m] for k in ("broken", "no_prescription_count", "torn", "external", "unfinished", "total", "delayed_writes") for m in ("median", "q1", "q3", "mean")}} for c in crow])
    save_part("e3", {"recommended": pick.to_dict(), "best_without_repair": plain.to_dict(), "rows": rows, "pause_curve": crow,
                     "pause_curve_schedule": base.name, "tuning_seeds": len(SEEDS["tune"]), "unseen_seeds": len(SEEDS["unseen"]),
                     "candidates": len(cands)})


# ---------------------------------------------------------------- E4 and E5 (need the running containers)
def e4_plans(log, seed):
    """Three plans per run: a random one, one that also uses the queue backup or the repair step, and a random one for
    the app with idempotency key and outbox."""
    rng, sp = random.Random(f"e4:{seed}"), Space(log)
    a, b = sp.plan(sp.random_vector(rng)), sp.plan(sp.random_vector(rng))
    kind = seed % 3
    b = b.with_(queue=int(rng.uniform(b.start, b.finish)) if kind != 1 else None, repair=kind != 0,
                pause_ms=30_000 if kind == 2 else 0)
    return [a, b, sp.plan(sp.random_vector(rng))]


def e4(name):
    from splitrestore import deployments
    from splitrestore.real_engine import RealEngine
    dep, rows, disagreements = deployments.get(name), [], []
    for seed in SEEDS["e4"]:
        log = simulate(seed, "low")
        engines = [RealEngine(dep, log)] * 2 + [RealEngine(dep, simulate(seed, "low", BOTH))]
        for i, (plan, engine) in enumerate(zip(e4_plans(log, seed), engines)):
            res, fast, real = engine.compare(plan)
            rows.append({"deployment": name, "seed": seed, "plan": i, "protected_app": i == 2, "queue_backed_up": plan.queue is not None,
                         "repair": plan.repair, "pause_s": plan.pause_ms / 1000, "events": len(log), "agree": res["agree"],
                         "same_findings": res["same_findings"], "record_differences": len(res["state_differences"]),
                         **{f"fast_{c}": fast.damage.counts[c] for c in CATEGORIES},
                         **{f"real_{c}": real.damage.counts[c] for c in CATEGORIES},
                         "fast_total": fast.damage.total, "real_total": real.damage.total,
                         **{f"s_{k}": v for k, v in real.times.items()}, "load_average": os.getloadavg()[0]})
            if not res["agree"]:
                disagreements.append({"seed": seed, "plan": plan.to_dict(), "differences": res["state_differences"][:5]})
            print(name, seed, i, "agree" if res["agree"] else "DISAGREE", f"{real.recovery_s:.1f}s", flush=True)
            write_csv(f"e4_{name}", rows)
    steps = ("restore", "repair", "restart", "finish_work", "recovery", "wipe")
    save_part(f"e4_{name}", {"deployment": name, "runs": len(rows), "agree": sum(r["agree"] for r in rows),
                             "disagreements": disagreements, "load_average": spread([r["load_average"] for r in rows]), "seeds": len(SEEDS["e4"]),
                             "seconds": {k: spread([r[f"s_{k}"] for r in rows]) for k in steps},
                             "damage_total": spread([r["real_total"] for r in rows]),
                             "damage": {c: spread([r[f"real_{c}"] for r in rows]) for c in CATEGORIES}})


def live(name):
    from splitrestore import deployments
    from splitrestore.live import run_live
    dep, rows, stores = deployments.get(name), [], []
    for seed in SEEDS["live"]:
        r = run_live(dep, seed, "busy", speed=LIVE_SPEED, step_s=45, at=0.5)
        c = r.comparison
        row = {"deployment": name, "seed": seed, "events": c["events"], "request_errors": c["request_errors"],
               "same_as_start": c["same_findings_as_start"], "same_as_end": c["same_findings_as_end"],
               "differences_to_start": c["record_differences_to_start"], "differences_to_end": c["record_differences_to_end"],
               "recording_differences": len(c["recording_differences"]), "recovery_s": r.times["recovery"]}
        for k in ("real", "fast_at_backup_start", "fast_at_backup_end"):
            row[f"{k}_total"] = c[k]["total"]
            row.update({f"{k}_{cat}": c[k]["counts"][cat] for cat in CATEGORIES})
        rows.append(row)
        stores += [{"deployment": name, "seed": seed, "store": s, "records": b["records"], "backup_seconds": b["seconds"],
                    "virtual_seconds": (b["end"] - b["start"]) / 1000, "writes_meanwhile": b["writes_meanwhile"]}
                   for s, b in c["backups"].items()]
        print(name, "live", seed, row["real_total"], row["fast_at_backup_start_total"], row["fast_at_backup_end_total"], flush=True)
    write_csv(f"live_{name}", rows)
    write_csv(f"live_{name}_backups", stores)
    save_part(f"live_{name}", {"runs": len(rows), "speed": LIVE_SPEED, "same_as_start": sum(r["same_as_start"] for r in rows),
                               "same_as_end": sum(r["same_as_end"] for r in rows),
                               "same_as_either": sum(r["same_as_start"] or r["same_as_end"] for r in rows),
                               "differences_to_start": spread([r["differences_to_start"] for r in rows]),
                               "differences_to_end": spread([r["differences_to_end"] for r in rows]),
                               "total_error_start": spread([abs(r["real_total"] - r["fast_at_backup_start_total"]) for r in rows]),
                               "real_total": spread([r["real_total"] for r in rows]),
                               "backup_seconds": {s: spread([b["backup_seconds"] for b in stores if b["store"] == s]) for s in BACKED_UP},
                               "writes_meanwhile": {s: spread([b["writes_meanwhile"] for b in stores if b["store"] == s]) for s in BACKED_UP},
                               "rows": rows})


# ---------------------------------------------------------------- E7
BOTH = ("idempotency", "outbox")
FIXES = {  # name -> (options of the app, changes to the schedule, what the payment company stores)
    "No protection": ((), {}, "full"),
    "Idempotency key": (BOTH[:1], {}, "full"),
    "Outbox": (BOTH[1:], {}, "full"),
    "Queue backup": ((), {"queue": True}, "full"),
    "Outbox and idempotency key": (BOTH, {}, "full"),
    "Repair step, ledger stores little": ((), {"repair": True}, "minimal"),
    "Repair step": ((), {"repair": True}, "full"),
    "All three": (BOTH, {"repair": True}, "full"),
}
E7_SCHEDULES = {"files first": ("files", "sensors", "orders"), "recommended order": ("orders", "sensors", "files")}


def e7_seed(seed):
    from dataclasses import replace

    from splitrestore.schedule import starts
    rows = []
    for name, (options, change, detail) in FIXES.items():
        log = simulate(seed, "normal", options)
        fe = FastEngine(log, ledger_detail=detail)
        assert fe.no_disaster().count == 0
        for label, order in E7_SCHEDULES.items():
            s, runs = replace(Schedule(order, 60), **change), []
            for t in starts(log, seed, 4):
                out = fe.evaluate(s.plan(t))
                rules = out.damage.by_rule()
                # The rules cannot see this: a rebuilt order that does not say who ordered or which box it is in
                nameless = sum(1 for k, v in out.state["orders"].items() if k.startswith("order/") and not v["box_id"])
                runs.append({"broken": out.damage.broken_score, "torn": out.damage.scores["torn"],
                             "external": out.damage.scores["external"], "unfinished": out.damage.scores["unfinished"],
                             "double_charges": rules.get("charged_once", 0), "nameless_orders": nameless,
                             "stuck_orders": rules.get("paid_order_is_finished", 0), "total": out.damage.total})
            rows.append({"seed": seed, "fix": name, "schedule": label, **{k: sum(r[k] for r in runs) / len(runs) for k in runs[0]}})
    return rows


def e7():
    rows = [r for p in pmap(e7_seed, SEEDS["e7"]) for r in p]
    write_csv("e7_fixes", rows)
    keys = [k for k in rows[0] if k not in ("seed", "fix", "schedule")]
    save_part("e7", {"seeds": len(SEEDS["e7"]), "rows": [
        {"fix": f, "schedule": s, **{k: spread([r[k] for r in rows if r["fix"] == f and r["schedule"] == s]) for k in keys}}
        for s in E7_SCHEDULES for f in FIXES]})


# ---------------------------------------------------------------- E8
E8 = {"snapshot, 1 s": (1, "snapshot"), "snapshot, 6 s": (6, "snapshot"), "naive export, 6 s": (6, "scan")}


def e8(name):
    """All backups start at the same moment, so every contradiction comes from the way the backup is taken."""
    from splitrestore import deployments
    from splitrestore.live import run_live
    dep, rows = deployments.get(name), []
    for seed in SEEDS["e8"]:
        for label, slow in E8.items():
            r = run_live(dep, seed, "busy", speed=LIVE_SPEED, at=0.4, slow=slow)
            c = r.comparison
            rows.append({"deployment": name, "seed": seed, "backup": label, "request_errors": c["request_errors"],
                         "recording_differences": len(c["recording_differences"]), "torn": c["real"]["counts"]["torn"],
                         "broken": c["broken_rules"], "broken_predicted": c["broken_rules_predicted"],
                         "record_differences": c["record_differences_to_start"],
                         "seconds": max(b["seconds"] for b in c["backups"].values()),
                         "writes_meanwhile": max(b["writes_meanwhile"] for b in c["backups"].values())})
            print(name, "e8", seed, label, "torn", rows[-1]["torn"], f"{rows[-1]['seconds']:.1f}s", flush=True)
            write_csv(f"e8_{name}", rows)
    save_part(f"e8_{name}", {"seeds": len(SEEDS["e8"]), "rows": [
        {"backup": b, **{k: spread([r[k] for r in rows if r["backup"] == b]) for k in
                         ("torn", "broken", "broken_predicted", "record_differences", "seconds", "writes_meanwhile")}} for b in E8]})


# ---------------------------------------------------------------- E6
def e6_schedules(args):
    seed, profile, weights, scheds = args
    b = Bench([seed], profile, 3, weighted(weights))
    return [{"seed": seed, "profile": profile, "weights": weights, "schedule": n, **b.rows(s)[0]} for n, s in scheds.items()]


def e6_search(args):
    seed, profile, weights = args
    space = Space(simulate(seed, profile))
    fe = lambda: FastEngine(space.log, weighted(weights))
    return {"seed": seed, "profile": profile, "weights": weights,
            "random": random_search(space, "torn", 100, seed, fe()).score, "guided": guided(space, "torn", 100, seed, fe()).score}


def e6():
    import json

    from .common import PARTS
    rec = json.loads((PARTS / "e3.json").read_text())
    make = lambda d: Schedule(tuple(d["order"]), d["step_s"], d["pause_s"], d["repair"], d["queue"])
    scheds = {**{k: v for k, v in baselines().items() if "instant" not in k}, "Best without repair": make(rec["best_without_repair"]),
              "Recommended": make(rec["recommended"])}
    seeds = SEEDS["e6"]
    settings = [("low", "default"), ("normal", "default"), ("high", "default")] + [("normal", w) for w in WEIGHTS if w != "default"]
    r1 = [r for p in pmap(e1_seed, [(s, p, w) for p, w in settings for s in seeds]) for r in p]
    r3 = [r for p in pmap(e6_schedules, [(s, p, w, scheds) for p, w in settings for s in seeds]) for r in p]
    r2 = pmap(e6_search, [(s, p, w) for p, w in settings for s in seeds])
    write_csv("e6_gap", r1)
    write_csv("e6_schedules", r3)
    write_csv("e6_search", r2)
    out = []
    for p, w in settings:
        sel = lambda rows: [r for r in rows if r["profile"] == p and r["weights"] == w]
        gap = e1_table(sel(r1))
        torn = {g["gap_s"]: g["torn"]["mean"] for g in gap}
        sch = {n: spread([r["broken"] for r in sel(r3) if r["schedule"] == n]) for n in scheds}
        srch = sel(r2)
        others = [v["mean"] for n, v in sch.items() if n not in ("Recommended", "Best without repair")]
        out.append({"profile": p, "weights": w, "seeds": len(seeds), "torn_by_gap": torn,
                    "gap_increases_torn": torn[0] == 0 and torn[300] > torn[60] > 0,
                    "schedules": sch, "recommended_is_best": sch["Recommended"]["mean"] <= min(others),
                    "recommended_reduction": 1 - sch["Recommended"]["mean"] / min(others),
                    "guided_better": sum(r["guided"] > r["random"] for r in srch),
                    "guided_equal": sum(r["guided"] == r["random"] for r in srch),
                    "guided_worse": sum(r["guided"] < r["random"] for r in srch)})
    save_part("e6", out)


PARTS_FN = {"e1": e1, "e2": e2, "e3": e3, "e6": e6, "e4-public": lambda: e4("public"), "e4-private": lambda: e4("private"),
            "live-public": lambda: live("public"), "live-private": lambda: live("private"), "e7": e7, "e8-public": lambda: e8("public"), "e8-private": lambda: e8("private")}

if __name__ == "__main__":
    for part in sys.argv[1:]:
        t = time.time()
        PARTS_FN[part]()
        print(f"{part} finished in {time.time() - t:.0f} s", flush=True)
