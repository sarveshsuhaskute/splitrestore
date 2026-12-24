"""Compares a recovery with the RPO and RTO targets in config/settings.yaml."""
from .config import settings
from .eventlog import clock


def measure(log, plan, recovery_s=None) -> dict:
    """Data loss is the age of the oldest backup when the disaster hits. The queue is not part of the RPO.
    Recovery time is only known when a real recovery was timed."""
    t = settings()["sla"]
    ages = {s: (log.end - plan.effective(v)) / 1000 for s, v in plan.times.items() if s != "queue"}
    worst = max(ages, key=ages.get)
    rpo = {"target_s": t["rpo_minutes"] * 60, "measured_s": ages[worst], "store": worst, "per_store_s": ages,
           "disaster_at": clock(log.end)}
    rpo["pass"] = rpo["measured_s"] <= rpo["target_s"]
    rto = {"target_s": t["rto_seconds"], "measured_s": recovery_s,
           "pass": None if recovery_s is None else recovery_s <= t["rto_seconds"]}
    return {"rpo": rpo, "rto": rto}
