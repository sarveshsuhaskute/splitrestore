"""The parts of the Kubernetes version that need no cluster: the checker's judgement and the app's new endpoints."""
import time

import pytest

from medroute import service
from splitrestore.cluster import Watcher

PRESCRIPTION = {"prescriptions/O-1": {"order_id": "O-1"}}
ORDER = {"order_id": "O-1", "box_id": "B-1", "amount": 1, "status": "PAID"}
PAID = {"orders": {"order/O-1": ORDER}, "files": PRESCRIPTION, "sensors": {}, "queue": {}, "ledger": {}}


def rules(found):
    return {v.rule for v in found}


def test_a_problem_counts_only_when_two_looks_agree():
    w, torn = Watcher(), {**PAID, "files": {}}
    assert not w.look(torn, waiting=0)
    assert "order_has_prescription" in rules(w.look(torn, waiting=0))
    assert not w.look({**PAID, "orders": {}}, waiting=0)


def test_an_order_that_still_waits_in_the_queue_is_not_wrong():
    w = Watcher()
    w.look(PAID, waiting=5)
    assert not w.look(PAID, waiting=5)
    w.look(PAID, waiting=0)
    assert rules(w.look(PAID, waiting=0)) == {"paid_order_is_finished"}


def test_a_full_queue_does_not_hide_lost_files():
    w, torn = Watcher(), {**PAID, "files": {}}
    w.look(torn, waiting=5)
    assert rules(w.look(torn, waiting=5)) == {"order_has_prescription"}


def test_liveness_fails_only_when_the_work_loop_stands_still():
    now = time.monotonic()
    assert service.admin({"beat": now - 30}, "GET", "/live")  # a store may be down for a while
    assert not service.admin({"beat": now - service.LIVE_SECONDS - 1}, "GET", "/live")
    assert service.admin({}, "GET", "/live")  # the API has no work loop


@pytest.mark.parametrize("path", ["/halt", "/restart"])
def test_nobody_can_stop_the_app_over_http_on_kubernetes(monkeypatch, path):
    monkeypatch.setenv("SR_ADMIN", "off")
    state = {"halted": False}
    assert service.admin(state, "POST", path) is None and not state["halted"]


def test_compose_can_still_stop_the_app(monkeypatch):
    monkeypatch.delenv("SR_ADMIN", raising=False)
    state = {"halted": False}
    assert service.admin(state, "POST", "/halt") and state["halted"]
