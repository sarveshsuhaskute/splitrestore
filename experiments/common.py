import copy
import csv
import json
import os
import statistics as st
from concurrent.futures import ProcessPoolExecutor

from splitrestore.config import ROOT, rules_file

RAW = ROOT / "results" / "raw"
PARTS = ROOT / "results" / "parts"
WORKERS = int(os.environ.get("SR_WORKERS", max(1, min(6, (os.cpu_count() or 2) // 2))))

# Every group of seeds is separate, so nothing is tuned on the runs that judge it.
SEEDS = {"e1": range(0, 24), "e2": range(500, 520), "tune": range(1000, 1020), "unseen": range(2000, 2030),
         "e4": range(3000, 3020), "live": range(3500, 3520), "e7": range(5000, 5030), "e8": range(5500, 5508), "e9": range(5600, 5605), "e6": range(4000, 4020)}


def pmap(fn, items):
    with ProcessPoolExecutor(WORKERS) as ex:
        return list(ex.map(fn, items))


def write_csv(name, rows):
    RAW.mkdir(parents=True, exist_ok=True)
    fields = list(dict.fromkeys(k for r in rows for k in r))
    with open(RAW / f"{name}.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fields, lineterminator="\n")
        w.writeheader()
        w.writerows({k: round(v, 4) if isinstance(v, float) else v for k, v in r.items()} for r in rows)


def read_csv(name):
    with open(RAW / f"{name}.csv", newline="") as f:
        return [{k: _num(v) for k, v in r.items()} for r in csv.DictReader(f)]


def _num(v):
    try:
        return float(v) if "." in v or "e-" in v else int(v)
    except ValueError:
        return {"True": True, "False": False}.get(v, v)


def spread(values):
    v = list(values)
    q = st.quantiles(v, n=4, method="inclusive") if len(v) > 1 else [v[0]] * 3
    return {"median": st.median(v), "q1": q[0], "q3": q[2], "mean": st.mean(v), "min": min(v), "max": max(v), "n": len(v)}


def save_part(name, data):
    PARTS.mkdir(parents=True, exist_ok=True)
    (PARTS / f"{name}.json").write_text(json.dumps(data, indent=1, sort_keys=True) + "\n")


WEIGHTS = {
    "default": lambda rid, s: s,
    "all equal": lambda rid, s: 1,
    "patient safety first": lambda rid, s: 10 if any(x in rid for x in ("alert", "unsafe", "hot")) else 1,
    "money first": lambda rid, s: 10 if any(x in rid for x in ("payment", "charged", "invoice", "paid")) else 1,
}


def weighted(name):
    """The rules file with other severities."""
    cfg = copy.deepcopy(rules_file())
    for r in cfg["rules"]:
        r["severity"] = WEIGHTS[name](r["id"], r["severity"])
    for r in cfg["lost"]:
        r["severity"] = WEIGHTS[name](r["entity"], r["severity"])
    return cfg
