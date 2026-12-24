"""Hand-made snapshots with known damage for every rule, next to clean ones that must report nothing."""
import copy

import pytest

from splitrestore.config import rules_file
from splitrestore.rules import check


def clean():
    return {
        "orders": {
            "order/1": {"order_id": "1", "box_id": "b1", "amount": 100, "status": "COMPLETED"},
            "order/2": {"order_id": "2", "box_id": "b2", "amount": 200, "status": "COMPLETED"},
            "box/b1": {"box_id": "b1", "order_id": "1", "status": "UNSAFE"},
            "box/b2": {"box_id": "b2", "order_id": "2", "status": "SAFE"}},
        "files": {
            "prescriptions/1": {"order_id": "1"}, "prescriptions/2": {"order_id": "2"},
            "invoices/1/c1": {"order_id": "1", "amount": 100}, "invoices/2/c2": {"order_id": "2", "amount": 200}},
        "sensors": {
            "reading/b1/1": {"reading_id": "b1/1", "box_id": "b1", "temp_dc": 95},
            "reading/b2/1": {"reading_id": "b2/1", "box_id": "b2", "temp_dc": 80},  # exactly at the limit is fine
            "alert/b1/1": {"alert_id": "b1/1", "reading_id": "b1/1", "box_id": "b1"}},
        "queue": {},
        "ledger": {
            "payment/1": {"order_id": "1", "amount": 100, "status": "SUCCESS"},
            "payment/2": {"order_id": "2", "amount": 200, "status": "SUCCESS"},
            "payment/3": {"order_id": "3", "amount": 300, "status": "FAILED"},  # a failed payment needs no order
            "capture/1/c1": {"order_id": "1", "capture_id": "c1"}, "capture/2/c2": {"order_id": "2", "capture_id": "c2"}},
    }


def drop(store, *keys):
    return lambda s: [s[store].pop(k) for k in keys]


def put(store, key, **value):
    return lambda s: s[store].__setitem__(key, {**s[store].get(key, {}), **value})


CASES = {
    "order_has_prescription": (drop("files", "prescriptions/1", "prescriptions/2"), 2),
    "completed_order_has_invoice": (drop("files", "invoices/1/c1"), 1),
    "invoice_has_order": (put("files", "invoices/9/c9", order_id="9", amount=1), 1),
    "hot_reading_has_alert": (put("sensors", "reading/b2/2", reading_id="b2/2", box_id="b2", temp_dc=81), 1),
    "alerted_box_is_unsafe": (put("orders", "box/b1", status="SAFE"), 1),
    "processed_once": (put("files", "invoices/1/c9", order_id="1", amount=100), 1),
    "payment_has_order": (put("orders", "order/2", amount=999), 1),
    "charged_once": (put("ledger", "capture/1/c9", order_id="1", capture_id="c9"), 1),
    "paid_order_is_finished": (put("orders", "order/2", status="PAID"), 1),
}


def test_clean_snapshot_has_zero_problems():
    assert check(clean()) == []
    assert check({s: {} for s in ("orders", "files", "sensors", "queue", "ledger")}) == []


def test_every_rule_has_a_hand_made_case():
    assert set(CASES) == {r["id"] for r in rules_file()["rules"]}


@pytest.mark.parametrize("rule", CASES)
def test_known_damage(rule):
    change, expected = CASES[rule]
    state = copy.deepcopy(clean())
    change(state)
    found = check(state)
    assert [v.rule for v in found] == [rule] * expected


def test_two_alerts_for_one_box_are_one_problem():
    s = clean()
    put("orders", "box/b1", status="SAFE")(s)
    put("sensors", "reading/b1/2", reading_id="b1/2", box_id="b1", temp_dc=99)(s)
    put("sensors", "alert/b1/2", alert_id="b1/2", reading_id="b1/2", box_id="b1")(s)
    assert [v.rule for v in check(s)] == ["alerted_box_is_unsafe"]


def test_missing_box_and_missing_order_are_found():
    s = clean()
    drop("orders", "box/b1")(s)
    assert [v.rule for v in check(s)] == ["alerted_box_is_unsafe"]
    s = clean()
    drop("orders", "order/1")(s)
    assert sorted(v.rule for v in check(s)) == ["invoice_has_order", "payment_has_order"]


def test_severities_and_categories_are_valid():
    for r in rules_file()["rules"]:
        assert 1 <= r["severity"] <= 5
        assert r["category"] in ("torn", "external", "unfinished")
    assert all(1 <= r["severity"] <= 5 for r in rules_file()["lost"])
