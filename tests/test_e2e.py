"""End to end on the running containers: traffic, backup, wipe, restore, check. Needs `make up`."""
import pytest

from splitrestore import deployments
from splitrestore.live import run_live
from splitrestore.plan import BackupPlan
from splitrestore.real_engine import RealEngine
from splitrestore.traffic import simulate

pytestmark = pytest.mark.e2e
M = 60_000


@pytest.fixture(scope="module", params=["public", "private"])
def dep(request):
    d = deployments.get(request.param)
    try:
        d.guard()
        d.store_health("queue")
    except Exception as e:
        pytest.fail(f"The {request.param} deployment is not running. Start it with `make up`. ({e})")
    return d


@pytest.mark.parametrize("name", ["torn", "queue", "repair"])
def test_real_engine_agrees_with_fast_engine(dep, name):
    log = simulate(1, "small")
    t = int(log.meta["traffic_end"] * 0.6)
    plan = {"torn": BackupPlan(t + 3 * M, t, t + M), "queue": BackupPlan(t + M, t, t + 2 * M, queue=t + M),
            "repair": BackupPlan(t, t + 2 * M, t + 2 * M, repair=True)}[name]
    result, fast, real = RealEngine(dep, log).compare(plan)
    assert result["agree"], result
    assert real.recovery_s > 0
    assert (fast.damage.count > 0) and real.damage.counts == fast.damage.counts


def test_wipe_really_destroys_the_stores_but_not_the_ledger(dep):
    dep.halt()
    dep.reset()
    dep.load("orders", {"order/X": {"order_id": "X", "box_id": "B", "customer_name": "T", "amount": 1, "status": "PAID"}})
    dep.load("files", {"prescriptions/X": {"order_id": "X"}})
    dep.backend.ledger.new_account()
    dep.backend.ledger.pay({"order_id": "X", "amount": 1})
    dep.wipe()
    assert dep.backend.files.list() == []
    assert not dep.health()["orders"]["ok"]
    assert "payment/X" in dep.backend.ledger.records()
    dep.reset()
    assert dep.read("orders") == {} and dep.health()["orders"]["ok"]


def test_live_disaster(dep):
    r = run_live(dep, seed=2, profile="small", speed=40, step_s=60)
    c = r.comparison
    assert c["request_errors"] == 0, r.errors[:3]
    assert c["recording_differences"] == []
    assert r.engine.no_disaster().count == 0
    assert r.real.damage.count > 0
    assert r.real.state["queue"] == {}
    assert all(h["ok"] for h in dep.health().values())  # everything looks green although data is damaged


def test_protected_app_agrees_with_fast_engine(dep):
    """Idempotency key and outbox in the real stores: the lost queue is refilled and nobody is charged twice."""
    log = simulate(4, "small", ("idempotency", "outbox"))
    t = int(log.meta["traffic_end"] * 0.6)
    result, fast, real = RealEngine(dep, log).compare(BackupPlan(t + M, t, t + M))
    assert result["agree"], result
    assert real.damage.counts["unfinished"] == 0 and "charged_once" not in real.damage.by_rule()
