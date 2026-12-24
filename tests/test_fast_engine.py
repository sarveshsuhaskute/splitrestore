"""Hand-computed damage for one order whose 15 writes are one minute apart (see conftest.hand_log)."""
import pytest

from splitrestore.explain import Explainer
from splitrestore.fast_engine import FastEngine
from splitrestore.plan import BackupPlan

M = 60_000


@pytest.fixture(scope="module")
def fe(hand_log):
    return FastEngine(hand_log)


def P(o, f, s, q=None, **kw):
    return BackupPlan(o * M, f * M, s * M, None if q is None else q * M, **kw)


def rules(outcome):
    return {(f.category, f.rule) for f in outcome.damage.findings}


def test_no_disaster_is_clean(fe):
    d = fe.no_disaster()
    assert d.count == d.total == d.lost_records == 0


def test_backup_after_everything_is_clean(fe):
    assert fe.evaluate(P(15, 15, 15)).damage.count == 0


@pytest.mark.parametrize("plan,expected", [
    # files backed up before the upload, orders and sensors at the end
    (P(15, 0, 15), {("torn", "order_has_prescription"), ("torn", "completed_order_has_invoice")}),
    # files backed up after the upload but before the invoice
    (P(15, 6, 15), {("torn", "completed_order_has_invoice")}),
    # orders backed up before the box was marked unsafe, sensors after the alert
    (P(13, 15, 14), {("torn", "alerted_box_is_unsafe")} - set()),
    # sensors backed up between hot reading and alert: the message is lost, no timing gap is to blame
    (P(12, 12, 12), {("unfinished", "hot_reading_has_alert")}),
    # everything at minute 5: the paid order is stuck because its message is gone
    (P(5, 5, 5), {("unfinished", "paid_order_is_finished"), ("lost", "lost_reading"), ("lost", "lost_alert"),
                  ("lost", "lost_unsafe_box")}),
    # orders before the order existed, the rest at the end
    (P(2, 15, 15), {("external", "payment_has_order"), ("torn", "invoice_has_order"), ("torn", "alerted_box_is_unsafe")}),
])
def test_known_damage(fe, plan, expected):
    out = fe.evaluate(plan)
    got = rules(out)
    if plan == P(13, 15, 14):  # the unsafe mark (minute 14) is inside the sensors backup time, so the gap is the cause
        assert got == {("torn", "alerted_box_is_unsafe")}
    else:
        assert got == expected


def test_unfinished_work_completes_when_the_queue_is_backed_up(fe):
    """An order still being processed is not damage: the restored message finishes it."""
    out = fe.evaluate(P(5, 5, 5, 5))
    assert out.state["orders"]["order/O-1"]["status"] == "COMPLETED"
    assert not {r for r in rules(out) if r[0] in ("torn", "unfinished")}
    # ... but the payment company already took the money at minute 6, so the customer is charged twice
    assert ("external", "charged_once") in rules(out)


def test_replay_after_the_invoice_does_not_charge_twice(fe):
    assert ("external", "charged_once") not in rules(fe.evaluate(P(7, 7, 7, 7)))


def test_old_files_backup_with_replayed_message_charges_twice(fe):
    assert ("external", "charged_once") in rules(fe.evaluate(P(7, 6, 15, 7)))


def test_restored_message_for_a_missing_order_is_dropped(fe):
    out = fe.evaluate(P(2, 5, 5, 5))
    assert out.dropped == [("msg/process-O-1", "dropped: order does not exist")]


def test_lost_records_are_not_counted_twice(fe):
    d = fe.evaluate(P(15, 0, 15)).damage
    assert d.counts == {"torn": 2, "lost": 0, "external": 0, "unfinished": 0}
    assert d.lost_records == 2  # the raw number still shows both files
    assert d.total == 4 + 3


def test_repair_rebuilds_what_the_ledger_knows(fe):
    out = fe.evaluate(P(2, 15, 15, repair=True))
    assert out.damage.count == 0
    assert any("Rebuilt order O-1" in r for r in out.repairs)
    # A prescription that is in no backup cannot be repaired
    left = rules(fe.evaluate(P(15, 0, 15, repair=True)))
    assert left == {("torn", "order_has_prescription")}


def test_repair_does_not_charge_twice(fe):
    out = fe.evaluate(P(5, 5, 5, 5, repair=True))
    assert ("external", "charged_once") not in rules(out)


def test_write_pause_makes_the_backups_equal(hand_log, fe):
    p = P(12, 14, 15, pause_ms=4 * M)
    assert p.cuts(hand_log) == {"orders": 12, "files": 12, "sensors": 12}
    short = P(12, 13, 15, pause_ms=2 * M)
    assert short.cuts(hand_log) == {"orders": 12, "files": 12, "sensors": 15}


def test_evaluation_never_changes_the_log(hand_log, fe):
    before = hand_log.digest()
    for t in range(16):
        fe.evaluate(P(t, 15 - t, t, t, repair=t % 2 == 0))
    assert hand_log.digest() == before
    assert fe.evaluate(P(15, 15, 15)).damage.count == 0


def test_explanation_names_box_times_and_gap(hand_log, fe):
    out = fe.evaluate(P(13, 15, 14))
    x = Explainer(hand_log, fe.truth).explain_all(out)[0]
    assert x["what"] == "Box B-1 is marked safe, but it overheated at 10:11."
    assert x["why"] == "The orders backup was taken at 10:13:00 and the sensor backup was taken at 10:14:00."
    assert x["customer"] == "Diya Rao"
    assert x["gap_seconds"] == 60
    assert [e["seq"] for e in x["evidence"]] == [1, 2, 3, 4, 11, 13, 14]
    assert x["evidence"][-1]["in_backup"] is False


def test_every_finding_can_be_explained(hand_log, fe):
    ex = Explainer(hand_log, fe.truth)
    for o in range(16):
        for f in range(16):
            for s in range(0, 16, 3):
                out = fe.evaluate(P(o, f, s, o if f % 2 else None))
                for x in ex.explain_all(out):
                    assert x["what"] and x["why"] and x["evidence"] and x["customer"] == "Diya Rao"
