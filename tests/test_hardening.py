"""Optional protections (idempotency key, outbox) and encrypted backups."""
import pytest

from splitrestore.fast_engine import FastEngine
from splitrestore.plan import BackupPlan
from splitrestore.traffic import simulate
from splitrestore.vault import BackupDamaged, Vault

BOTH = ("idempotency", "outbox")


def damage(seed, options, **plan):
    fe = FastEngine(simulate(seed, "normal", options))
    assert fe.no_disaster().count == 0
    ds = [fe.evaluate(BackupPlan.aligned(t, **{k: t for k in plan})).damage.by_rule() for t in range(1_000_000, 1_600_000, 20_000)]
    return {r: sum(d.get(r, 0) for d in ds) for r in ("charged_once", "paid_order_is_finished", "hot_reading_has_alert")}


def test_protections_do_not_change_the_other_writes():
    a, b = simulate(3), simulate(3, options=BOTH)
    writes = lambda log: [(e.vtime, e.key, e.value) for e in log.events
                          if not e.key.startswith("outbox/") and e.event != "message finished"]
    assert writes(a) == writes(b)


def test_outbox_finishes_all_work_but_can_charge_twice_without_a_key():
    none, outbox, both = (sum_runs(o) for o in ((), ("outbox",), BOTH))
    assert none["paid_order_is_finished"] > 0 and none["charged_once"] == 0
    assert outbox["paid_order_is_finished"] == outbox["hot_reading_has_alert"] == 0 and outbox["charged_once"] > 0
    assert both == {"charged_once": 0, "paid_order_is_finished": 0, "hot_reading_has_alert": 0}


def sum_runs(options):
    runs = [damage(s, options) for s in range(4)]
    return {k: sum(r[k] for r in runs) for k in runs[0]}


def test_vault_refuses_changed_swapped_and_foreign_backups():
    v, sealed = Vault("11" * 32), Vault("11" * 32).seal("a", b"Diya Rao")
    assert v.open("a", sealed) == b"Diya Rao" and b"Diya" not in sealed
    for name, data, vault in (("a", sealed[:-1] + bytes([sealed[-1] ^ 1]), v), ("b", sealed, v), ("a", sealed, Vault("22" * 32))):
        with pytest.raises(BackupDamaged):
            vault.open(name, data)


def test_the_scaled_app_cannot_exhaust_the_database():
    """Happened in E9: four API pods with 12 threads each needed 96 of PostgreSQL's 100 connections."""
    import yaml

    from experiments.k8s import API_THREADS, WORKERS
    from splitrestore.config import ROOT
    docs = yaml.safe_load_all((ROOT / "infra/k8s/medroute.yaml").read_text().replace("__HOSTS__", "[]"))
    pods = next(d for d in docs if d["kind"] == "HorizontalPodAutoscaler")["spec"]["maxReplicas"]
    stores = 2
    assert (pods * API_THREADS + WORKERS) * stores <= 0.7 * 97  # 3 of the 100 connections are reserved, and some must stay free
