"""Merges the experiment parts into results/summary.json and draws every chart and table.  python -m experiments.report"""
import json
import platform

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from splitrestore.config import ROOT
from splitrestore.model import PATH as MODEL_PATH

from .common import PARTS, read_csv, spread

CHARTS, TABLES = ROOT / "results" / "charts", ROOT / "results" / "tables"
BLUE, ORANGE, AQUA, YELLOW, INK, DIM, GRID = "#257de0", "#f47230", "#00b894", "#f2a600", "#191919", "#666666", "#e3e6ea"
METHOD = {"random": ("Random", YELLOW), "guided": ("Guided", BLUE), "ai": ("AI-guided", ORANGE), "ai_rank_only": ("AI ranking only", AQUA)}
STEP = {"recovery": "Whole recovery", "restore": "Restore all stores", "repair": "Repair step (only plans with repair)", "restart": "Restart the app",
        "finish_work": "Finish remaining work"}

plt.rcParams.update({"font.size": 11, "axes.spines.top": False, "axes.spines.right": False, "axes.edgecolor": "#b8bfc7",
                     "axes.grid": True, "grid.color": GRID, "axes.axisbelow": True, "axes.titleweight": "bold", "axes.titlesize": 12,
                     "axes.titlelocation": "left", "text.color": INK, "axes.labelcolor": DIM, "xtick.color": DIM, "ytick.color": DIM,
                     "legend.frameon": False, "figure.dpi": 150, "lines.linewidth": 2})


def m(s, d=1):
    return f"{s['median']:.{d}f} ({s['q1']:.{d}f} to {s['q3']:.{d}f})"


def half_up(v, d=1):
    """Rounds 76.85 to 76.9, like the dashboard does."""
    return f"{v + 1e-9:.{d}f}"


def table(name, head, rows):
    TABLES.mkdir(parents=True, exist_ok=True)
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)] + ["| " + " | ".join(map(str, r)) + " |" for r in rows]
    (TABLES / f"{name}.md").write_text("\n".join(out) + "\n")


def save(fig, name):
    CHARTS.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(CHARTS / f"{name}.png", metadata={"Software": None})
    plt.close(fig)


def e1(d):
    fig, ax = plt.subplots(1, 2, figsize=(10.5, 4))
    x = [g["gap_s"] for g in d["by_gap"]]
    ax[0].plot(x, [g["torn"]["median"] for g in d["by_gap"]], color=BLUE, marker="o")
    ax[0].fill_between(x, [g["torn"]["q1"] for g in d["by_gap"]], [g["torn"]["q3"] for g in d["by_gap"]], color=BLUE, alpha=.12, lw=0)
    ax[0].set(title="Torn damage grows with the gap", xlabel="Time between first and last backup (s)", ylabel="Torn score (median, middle half)", ylim=0)
    orders = sorted(d["torn_by_order"].items(), key=lambda kv: -kv[1][-1]["median"])
    for (o, pts), c in zip((orders[0], orders[-1]), (ORANGE, BLUE)):
        ax[1].plot(x, [p["median"] for p in pts], color=c, marker="o", label=o.replace(">", " > "))
        ax[1].fill_between(x, [p["q1"] for p in pts], [p["q3"] for p in pts], color=c, alpha=.12, lw=0)
    ax[1].set(title="Worst and best backup order", xlabel="Time between first and last backup (s)", ylabel="Torn score", ylim=0)
    ax[1].legend()
    save(fig, "e1_gap")
    table("e1", ["Gap (s)", "Torn problems", "Torn score", "External score", "Unfinished score", "Lost score", "Total score"],
          [[g["gap_s"], m(g["torn_count"]), *(m(g[k]) for k in ("torn", "external", "unfinished", "lost", "total"))] for g in d["by_gap"]])
    table("e1_orders", ["Backup order", "Torn score at 60 s", "at 180 s", "at 300 s"],
          [[o.replace(">", " > "), *(m(next(p for p in pts if p["gap_s"] == g)) for g in (60, 180, 300))] for o, pts in orders])


def e2(d):
    names = {"small_torn": "Small runs, torn damage", "small_total": "Small runs, total damage", "normal_torn": "Normal runs, torn damage"}
    fig, axes = plt.subplots(1, 3, figsize=(13, 4.2), sharey=True)
    rows = []
    for ax, (k, title) in zip(axes, names.items()):
        for name, r in d[k]["methods"].items():
            label, color = METHOD[name]
            ax.plot(range(1, d[k]["budget"] + 1), [100 * v for v in r["mean"]], color=color, label=label)
            at = lambda i: f"{100 * r['mean'][i - 1]:.0f}%"
            n = r["tests_needed"]["0.95"]
            rows.append([title, label, at(10), at(25), at(50), at(100), f"{100 * r['final_share']['mean']:.1f}%", f"{n['reached']} of {n['runs']}",
                         f"{n['median_tests_all_runs']:g}" if n["reached"] > n["runs"] / 2 else "not reached in most runs", f"{r['seconds']['median']:.2f}"])
        ax.set(title=title, xlabel="Plans tested", ylim=(0, 103))
    axes[0].set_ylabel("Share of the worst known score (mean, %)")
    axes[0].legend(loc="lower right")
    save(fig, "e2_search")
    table("e2", ["Runs", "Method", "10 tests", "25 tests", "50 tests", "100 tests", "End", "Runs reaching 95%", "Median tests to 95%", "Seconds"], rows)


def e3(d):
    fig, ax = plt.subplots(figsize=(9.5, 4))
    rows = d["rows"][::-1]
    v = [r["broken"]["median"] for r in rows]
    ax.barh(range(len(rows)), v, height=.5, color=[BLUE if r["name"] == "Recommended" else "#b4bcc5" for r in rows])
    ax.errorbar(v, range(len(rows)), xerr=[[a - r["broken"]["q1"] for a, r in zip(v, rows)], [r["broken"]["q3"] - a for a, r in zip(v, rows)]],
                fmt="none", ecolor=DIM, capsize=3, lw=1.2)
    for i, r in enumerate(rows):
        ax.text(r["broken"]["q3"] + 2, i, f"{v[i]:.1f}", va="center")
    ax.set_yticks(range(len(rows)), [r["name"] for r in rows])
    ax.grid(axis="y", visible=False)
    ax.set(title=f"Damage from broken rules on {d['unseen_seeds']} unseen runs", xlabel="Score (median and middle half, lower is better)")
    save(fig, "e3_schedules")

    fig, ax = plt.subplots(figsize=(8, 4))
    for rep, key, c, label in ((False, "torn", BLUE, "Torn, no repair"), (False, "broken", ORANGE, "All broken rules, no repair"),
                               (True, "broken", AQUA, "All broken rules, with repair")):
        pts = [p for p in d["pause_curve"] if p["repair"] == rep]
        ax.plot([p["pause_s"] for p in pts], [p[key]["mean"] for p in pts], marker="o", color=c, label=label)
    ax.set(title="Write pause against damage", xlabel="Write pause (s)", ylabel="Mean score", ylim=0)
    ax.legend(loc="center right")
    save(fig, "e3_pause")
    table("e3", ["Schedule", "Details", "Broken-rule score", "Mean", "Broken rules", "Orders without prescription", "Torn", "External", "Unfinished", "Total score", "Delayed writes"],
          [[r["name"], r["details"], m(r["broken"]), f"{r['broken']['mean']:.1f}", m(r["broken_count"]), m(r["no_prescription_count"]), m(r["torn"]),
            m(r["external"]), m(r["unfinished"]), m(r["total"]), f"{r['delayed_writes']['mean']:.0f}"] for r in d["rows"]])
    table("e3_pause", ["Pause (s)", "Repair", "Torn", "External", "Unfinished", "Broken-rule score", "Total score", "Delayed writes"],
          [[c["pause_s"], "yes" if c["repair"] else "no", *(f"{c[k]['mean']:.1f}" for k in ("torn", "external", "unfinished", "broken", "total")),
            f"{c['delayed_writes']['mean']:.0f}"] for c in d["pause_curve"]])


def e45(d, live):
    deps = [n for n in ("public", "private") if n in d]
    if not deps:
        return
    table("e4", ["Deployment", "Plans on real stores", "Seeds", "Identical to the fast engine", "Agreement"],
          [[n, d[n]["runs"], d[n]["seeds"], d[n]["agree"], f"{100 * d[n]['agree'] / d[n]['runs']:.0f}%"] for n in deps])
    table("e5", ["Step (real seconds)", *deps], [[label, *(m(d[n]["seconds"][k], 2) for n in deps)] for k, label in STEP.items()])
    fig, ax = plt.subplots(figsize=(9, 3.8))
    keys = [k for k in STEP if k != "recovery"][::-1] + ["recovery"]
    for j, (n, c) in enumerate(zip(deps, (BLUE, ORANGE))):
        y = [i + (0.19 if j == 0 else -0.19) for i in range(len(keys))]
        v = [d[n]["seconds"][k]["median"] for k in keys]
        ax.barh(y, v, height=.34, color=c, label=n)
        for a, b in zip(y, v):
            ax.text(b, a, f" {b:.2f}", va="center", fontsize=9)
    ax.set_yticks(range(len(keys)), [STEP[k] for k in keys])
    ax.grid(axis="y", visible=False)
    ax.set(title="Recovery time on one laptop (not real AWS performance)", xlabel="Seconds (median)")
    ax.legend(loc="lower right")
    save(fig, "e5_recovery")
    if live:
        table("live", ["Deployment", "Live runs", "Same problems as at backup start", "Same as at backup end", "Records differing from start", "Records differing from end", "Largest score difference from start", "Real total score", "Files backup (s)", "Writes during files backup"],
              [[n, r["runs"], r["same_as_start"], r["same_as_end"], m(r["differences_to_start"]), m(r["differences_to_end"]), f"{r['total_error_start']['max']:.0f}", m(r["real_total"], 0), m(r["backup_seconds"]["files"], 2),
                m(r["writes_meanwhile"]["files"])] for n, r in live.items()])


def e6(d):
    yes = lambda b: "yes" if b else "NO"
    table("e6", ["Traffic", "Severity weights", "Torn damage grows with the gap", "Recommended plan beats every baseline", "Reduction of the mean", "Guided search better / equal / worse than random"],
          [[r["profile"], r["weights"], yes(r["gap_increases_torn"]), yes(r["recommended_is_best"]), f"{100 * r['recommended_reduction']:.0f}%",
            f"{r['guided_better']} / {r['guided_equal']} / {r['guided_worse']}"] for r in d])


def e7(d):
    rows = [r for r in d["rows"] if r["schedule"] == "files first"][::-1]
    fig, ax = plt.subplots(1, 2, figsize=(11.5, 4), sharey=True, width_ratios=(3, 2))
    y = range(len(rows))
    for a, key, title, digits in ((ax[0], "broken", "Damage from broken rules (mean score)", 1), (ax[1], "double_charges", "Double charges per disaster (mean)", 2)):
        v = [r[key]["mean"] for r in rows]
        a.barh(y, v, height=.5, color=[BLUE if "Repair" in r["fix"] or r["fix"] == "All three" else "#b4bcc5" for r in rows] if key == "broken" else ORANGE)
        for i, x in enumerate(v):
            a.text(x, i, f" {half_up(x, digits)}", va="center", fontsize=9)
        a.set(title=title)
        a.grid(axis="y", visible=False)
        a.margins(x=.14)
    ax[0].set_yticks(y, [r["fix"] for r in rows])
    save(fig, "e7_fixes")
    table("e7", ["Backup order", "Protection", "Broken-rule score (mean)", "Torn", "External", "Unfinished", "Double charges", "Stuck orders", "Rebuilt orders without a name"],
          [[r["schedule"], r["fix"], *(half_up(r[k]["mean"]) for k in ("broken", "torn", "external", "unfinished")),
            *(f"{r[k]['mean']:.2f}" for k in ("double_charges", "stuck_orders", "nameless_orders"))] for r in d["rows"]])


def e8(d):
    table("e8", ["Deployment", "Backup", "Runs", "Longest backup (s)", "Writes meanwhile", "Torn problems", "Broken rules", "Broken rules predicted"],
          [[n, r["backup"], x["seeds"], m(r["seconds"]), m(r["writes_meanwhile"], 0), m(r["torn"]), m(r["broken"]), m(r["broken_predicted"])]
           for n, x in d.items() for r in x["rows"]])


def e9(d):
    fig, ax = plt.subplots(1, 2, figsize=(11, 3.8))
    x = [r["workers"] for r in d["scaling"]]
    ax[0].plot(x, [r["seconds"]["median"] for r in d["scaling"]], color=BLUE, marker="o")
    ax[0].fill_between(x, [r["seconds"]["q1"] for r in d["scaling"]], [r["seconds"]["q3"] for r in d["scaling"]], color=BLUE, alpha=.12, lw=0)
    ax[0].set(title=f"Time to finish {d['orders']} waiting orders", xlabel="Worker pods", ylabel="Seconds (median)", ylim=0, xticks=x)
    a = d["autoscaling"]["rows"]
    ax[1].step([r["second"] for r in a], [r["pods"] for r in a], color=BLUE, where="post")
    ax[1].set(title="API pods under constant load", xlabel="Seconds of load", ylabel="Pods", ylim=0)
    save(fig, "e9_kubernetes")
    table("e9_scaling", ["Worker pods", "Seconds", "Speed-up", "Broken rules"], [[r["workers"], m(r["seconds"]), f"{r['speedup']:.1f}x", r["broken_rules"]] for r in d["scaling"]])
    table("e9_failover", ["Idempotency key", "Runs", "Pods killed", "Orders finished", "Double charges", "Other broken rules", "Seconds"],
          [["on" if r["idempotency"] else "off", r["runs"], r["killed_pods"], f"{r['completed']} of {r['orders']}", r["double_charges"], r["other_broken_rules"], m(r["seconds"])] for r in d["failover"]])
    table("e9_autoscaling", ["Seconds of load", "API pods", "Requests per second", "Median response (ms)"],
          [[r["second"], r["pods"], f"{r['requests_per_second']:.0f}", "" if r["median_ms"] is None else f"{r['median_ms']:.0f}"] for r in a])


def fill_report():
    """Put the generated tables between their markers in docs/REPORT.md."""
    import re
    doc = ROOT / "docs" / "REPORT.md"

    def put(match):
        f = TABLES / f"{match[1]}.md"
        return f"<!-- table:{match[1]} -->\n{f.read_text() if f.exists() else 'Not run yet.' + chr(10)}<!-- /table -->"
    doc.write_text(re.sub(r"<!-- table:(\w+) -->\n.*?<!-- /table -->", put, doc.read_text(), flags=re.S))


def main():
    parts = {f.stem: json.loads(f.read_text()) for f in sorted(PARTS.glob("*.json"))}
    out = {k: parts[k] for k in ("e1", "e2", "e3", "e6", "e7", "e9") if k in parts}
    out["e8"] = {n: parts[f"e8_{n}"] for n in ("public", "private") if f"e8_{n}" in parts}
    out["e4"] = {n: parts[f"e4_{n}"] for n in ("public", "private") if f"e4_{n}" in parts}
    out["live"] = {n: parts[f"live_{n}"] for n in ("public", "private") if f"live_{n}" in parts}
    for n, part in out["e4"].items():  # the repair step has a duration only in plans that use it
        part["seconds"]["repair"] = spread([r["s_repair"] for r in read_csv(f"e4_{n}") if r["repair"]])
    metrics = MODEL_PATH.with_suffix(".json")
    if metrics.exists():
        out["model"] = json.loads(metrics.read_text())
        table("model", ["Measure", "Value"], [[k.replace("_", " "), f"{v:.3f}" if isinstance(v, float) else v] for k, v in out["model"].items()])
    out["machine"] = f"{platform.system()} {platform.machine()}, Python {platform.python_version()}"
    for name, fn in (("e1", e1), ("e2", e2), ("e3", e3), ("e6", e6), ("e7", e7), ("e8", e8), ("e9", e9)):
        if out.get(name):
            fn(out[name])
    e45(out["e4"], out["live"])
    (ROOT / "results" / "summary.json").write_text(json.dumps(out, indent=1, sort_keys=True) + "\n")
    fill_report()
    missing = [k for k in ("e1", "e2", "e3", "e6", "e7", "e8", "e9") if not out.get(k)] + [f"e4 {n}" for n in ("public", "private") if n not in out["e4"]]
    print("Wrote results/summary.json, charts and tables" + (f". Not run yet: {', '.join(missing)}" if missing else ""))


if __name__ == "__main__":
    main()
