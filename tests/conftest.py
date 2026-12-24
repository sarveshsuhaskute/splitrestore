import pytest

from splitrestore.eventlog import EventLog

MIN = 60_000


@pytest.fixture(scope="session")
def hand_log():
    """One order, written by hand, with exactly one write per virtual minute.

    1 upload  2 payment  3 order  4 box  5 message  6 charge  7 invoice  8 completed  9 message done
    10 cool reading  11 hot reading  12 message  13 alert  14 box unsafe  15 message done
    """
    log = EventLog({"seed": "hand", "traffic_end": 15 * MIN})
    order = {"order_id": "O-1", "box_id": "B-1", "customer_name": "Diya Rao", "amount": 5000, "status": "PAID",
             "prescription_key": "prescriptions/O-1"}
    box = {"box_id": "B-1", "order_id": "O-1", "customer_name": "Diya Rao", "status": "SAFE"}
    cap = {"capture_id": "CAP-O-1-1", "order_id": "O-1", "amount": 5000, "customer_name": "Diya Rao"}
    inv = {"invoice_id": "INV-CAP-O-1-1", "order_id": "O-1", "capture_id": "CAP-O-1-1", "customer_name": "Diya Rao",
           "amount": 5000}
    hot = {"type": "overheat", "reading_id": "B-1/0002", "box_id": "B-1", "temp_dc": 94}
    rows = [
        ("files", "prescriptions/O-1", {"order_id": "O-1", "customer_name": "Diya Rao", "medicine": "Insulin"},
         "prescription uploaded", None),
        ("ledger", "payment/O-1", {"payment_id": "PAY-O-1", "order_id": "O-1", "box_id": "B-1",
                                   "customer_name": "Diya Rao", "amount": 5000, "status": "SUCCESS"},
         "payment succeeded", ("files", "prescriptions/O-1")),
        ("orders", "order/O-1", order, "order created", ("ledger", "payment/O-1")),
        ("orders", "box/B-1", box, "box assigned", ("orders", "order/O-1")),
        ("queue", "msg/process-O-1", {"type": "process_order", "order_id": "O-1"}, "message queued",
         ("orders", "order/O-1")),
        ("ledger", "capture/O-1/CAP-O-1-1", cap, "money taken by payment company", ("queue", "msg/process-O-1")),
        ("files", "invoices/O-1/CAP-O-1-1", inv, "invoice created", ("ledger", "capture/O-1/CAP-O-1-1")),
        ("orders", "order/O-1", {**order, "status": "COMPLETED", "invoice_key": "invoices/O-1/CAP-O-1-1"},
         "order completed", ("files", "invoices/O-1/CAP-O-1-1")),
        ("queue", "msg/process-O-1", None, "message finished", ("queue", "msg/process-O-1")),
        ("sensors", "reading/B-1/0001", {"reading_id": "B-1/0001", "box_id": "B-1", "temp_dc": 40},
         "temperature reading saved", ("orders", "box/B-1")),
        ("sensors", "reading/B-1/0002", {"reading_id": "B-1/0002", "box_id": "B-1", "temp_dc": 94},
         "temperature reading saved", ("orders", "box/B-1")),
        ("queue", "msg/overheat-B-1-0002", hot, "message queued", ("sensors", "reading/B-1/0002")),
        ("sensors", "alert/B-1/0002", {"alert_id": "B-1/0002", "reading_id": "B-1/0002", "box_id": "B-1",
                                       "temp_dc": 94}, "overheating alert saved", ("sensors", "reading/B-1/0002")),
        ("orders", "box/B-1", {**box, "status": "UNSAFE"}, "box marked unsafe", ("sensors", "alert/B-1/0002")),
        ("queue", "msg/overheat-B-1-0002", None, "message finished", ("queue", "msg/overheat-B-1-0002")),
    ]
    for i, (store, key, value, event, cause) in enumerate(rows, 1):
        log.append(i * MIN, store, key, "put" if value else "delete", value, event, cause)
    return log
