"""Incident report, built only from measured results."""
from collections import Counter

from .config import settings
from .eventlog import clock

LABEL = {"torn": "TORN: restored stores contradict each other", "external": "EXTERNAL: the app disagrees with the payment company",
         "unfinished": "UNFINISHED: work lost with its queue message", "lost": "LOST: written after the backup"}


def actions(damage, plan, sla) -> list[str]:
    c, out = damage.counts, []
    if c["external"]:
        out.append("Compare the orders with the payment company's records, rebuild missing orders and refund double charges.")
    if any(f.rule in ("alerted_box_is_unsafe", "hot_reading_has_alert", "lost_unsafe_box", "lost_alert") for f in damage.findings):
        out.append("Stop delivery of every box listed below until its temperature history has been checked.")
    if c["torn"]:
        out.append("Take the backups closer together, or hold writes until the last backup has started. "
                   "A pause that ends earlier can make the damage worse.")
    if any(f.rule == "order_has_prescription" for f in damage.findings):
        out.append("Ask the affected customers to upload their prescription again. No repair can recreate this file.")
    if c["unfinished"]:
        out.append("Put stuck orders back into the queue. Consider backing up the queue or using a transactional outbox.")
    if not plan.repair and damage.broken_rules:
        out.append("Run the repair step after the restore and before the app restarts.")
    if not sla["rpo"]["pass"]:
        out.append(f"Back up more often: the oldest backup ({sla['rpo']['store']}) was "
                   f"{sla['rpo']['measured_s'] / 60:.1f} minutes old.")
    if sla["rto"]["pass"] is False:
        out.append("Recovery took longer than allowed: find the slowest step in the recovery times.")
    return out or ["No action is needed for this run. This does not prove that the plan is safe in other runs."]


def build(log, outcome, explained, sla, deployment, times=None, marks=None) -> dict:
    d, plan = outcome.damage, outcome.plan
    timeline = [{"time": clock(0), "text": "Traffic starts"}]
    if plan.pause_ms:
        timeline.append({"time": clock(plan.start), "text": f"Write pause of {plan.pause_ms / 1000:g} s starts"})
    for s, t in sorted(plan.times.items(), key=lambda x: x[1]):
        timeline.append({"time": clock(t), "text": f"Backup of {s} taken"})
    if "queue" not in plan.times:
        timeline.append({"time": clock(plan.finish), "text": "The queue is not backed up"})
    timeline.append({"time": clock(log.end), "text": "Disaster: orders, files, sensors and queue are destroyed"})
    if sla["rto"]["measured_s"] is not None:
        timeline.append({"time": clock(log.end), "text": f"All stores restored and app idle again after "
                                                         f"{sla['rto']['measured_s']:.1f} real seconds"})
    affected = {}
    for x in explained:
        if not x["rule"].startswith("lost_") and x["customer"]:
            affected.setdefault((x["customer"], x["order_id"]), []).append(x)
    causes = Counter(x["why"] for x in explained if not x["rule"].startswith("lost_"))
    passed = not d.broken_rules and sla["rpo"]["pass"] and sla["rto"]["pass"] is not False
    return {
        "title": f"Restore test of the {deployment} deployment", "deployment": deployment,
        "seed": log.meta.get("seed"), "result": "PASS" if passed else "FAIL",
        "summary": f"{d.count} problems with a total damage score of {d.total}. "
                   f"{len(affected)} customers' orders are contradictory, wrongly charged, stuck or incomplete. "
                   f"{d.lost_records} records written after the backups are missing.",
        "counts": d.counts, "scores": d.scores, "total_score": d.total, "lost_records": d.lost_records,
        "sla": sla, "plan": plan.to_dict(), "plan_times": {s: clock(t) for s, t in plan.times.items()},
        "timeline": timeline, "recovery_steps_s": times or {},
        "affected": [{"customer": c, "order_id": o, "problems": [{k: p[k] for k in ("category", "severity", "what", "why")}
                                                                 for p in ps]} for (c, o), ps in sorted(affected.items(), key=lambda x: x[0][1])],
        "causes": [{"text": t, "problems": n} for t, n in causes.most_common(5)],
        "repairs": outcome.repairs, "actions": actions(d, plan, sla),
        "note": "Virtual times come from the simulated clock. Real seconds were measured on a laptop and do not "
                "represent the performance of a real cloud.",
    }


def to_markdown(r) -> str:
    sla, L = r["sla"], []
    verdict = {True: "PASS", False: "FAIL", None: "not measured"}
    rto = sla["rto"]["measured_s"]
    L += [f"# Incident report: {r['title']}", "", f"**Result: {r['result']}**", "", r["summary"], "",
          "## Targets", "", "| Target | Limit | Measured | Result |", "|---|---|---|---|",
          f"| RPO (data loss) | {sla['rpo']['target_s'] / 60:g} min | {sla['rpo']['measured_s'] / 60:.1f} min ({sla['rpo']['store']}) | {verdict[sla['rpo']['pass']]} |",
          f"| RTO (recovery time) | {sla['rto']['target_s']:g} s | {'not measured' if rto is None else f'{rto:.1f} s'} | {verdict[sla['rto']['pass']]} |",
          "", "## Timeline", ""]
    L += [f"- {t['time']} {t['text']}" for t in r["timeline"]]
    L += ["", "## Impact", "", "| Category | Problems | Score |", "|---|---|---|"]
    L += [f"| {LABEL[c]} | {r['counts'][c]} | {r['scores'][c]} |" for c in ("torn", "external", "unfinished", "lost")]
    if r["affected"]:
        L += ["", "### Affected customers", ""]
        for a in r["affected"]:
            L.append(f"- **{a['customer']}** (order {a['order_id']})")
            L += [f"  - [{p['category'].upper()}, severity {p['severity']}] {p['what']} {p['why']}" for p in a["problems"]]
    L += ["", "## Cause", ""]
    L += [f"- {c['text']} ({c['problems']} problems)" for c in r["causes"]] or ["- No contradiction was found."]
    if r["repairs"]:
        L += ["", "## Repairs made", ""] + [f"- {x}" for x in r["repairs"]]
    L += ["", "## Recommended action", ""] + [f"{i}. {a}" for i, a in enumerate(r["actions"], 1)]
    if r["recovery_steps_s"]:
        L += ["", "## Recovery steps (real seconds)", "", "| Step | Seconds |", "|---|---|"]
        L += [f"| {k.replace('_', ' ')} | {v:.2f} |" for k, v in r["recovery_steps_s"].items()]
    return "\n".join(L + ["", f"_{r['note']}_", ""])
