"""MedRoute business logic: one copy of the code for every deployment.

Each handler is a generator that yields after each committed write. The simulator puts virtual delays
at those points; Lambda and the worker containers simply run the generator to the end with `run`.

`ctx` offers get/put/list/send plus pay/capture, which call the external payment company.
Every write names the earlier write that caused it, so that damage can be traced later.
"""

HOT_LIMIT_DC = 80  # medicines must stay at or below 8.0 C; temperatures are stored in tenths of a degree


def run(gen):
    result = None
    while True:
        try:
            next(gen)
        except StopIteration as stop:
            result = stop.value
            return result


def upload_prescription(ctx, r):
    ctx.put("files", f"prescriptions/{r['order_id']}",
            {"order_id": r["order_id"], "customer_name": r["customer_name"], "medicine": r["medicine"]},
            "prescription uploaded")
    yield


def checkout(ctx, r):
    """The customer pays, the order and its delivery box are saved, and processing is queued."""
    oid, box_id = r["order_id"], r["box_id"]
    rx = f"prescriptions/{oid}"
    ctx.pay({"payment_id": f"PAY-{oid}", "order_id": oid, "box_id": box_id, "customer_name": r["customer_name"],
             "amount": r["amount"], "status": "SUCCESS"}, cause=("files", rx))
    yield
    ctx.put("orders", f"order/{oid}",
            {"order_id": oid, "box_id": box_id, "customer_name": r["customer_name"], "amount": r["amount"],
             "status": "PAID", "prescription_key": rx},
            "order created", cause=("ledger", f"payment/{oid}"))
    yield
    ctx.put("orders", f"box/{box_id}",
            {"box_id": box_id, "order_id": oid, "customer_name": r["customer_name"], "status": "SAFE"},
            "box assigned", cause=("orders", f"order/{oid}"))
    yield
    ctx.send(f"msg/process-{oid}", {"type": "process_order", "order_id": oid}, cause=("orders", f"order/{oid}"))
    yield


def sensor_reading(ctx, r):
    key = f"{r['box_id']}/{r['n']:04d}"
    ctx.put("sensors", f"reading/{key}",
            {"reading_id": key, "box_id": r["box_id"], "temp_dc": r["temp_dc"]},
            "temperature reading saved", cause=("orders", f"box/{r['box_id']}"))
    yield
    if r["temp_dc"] > HOT_LIMIT_DC:
        ctx.send(f"msg/overheat-{key.replace('/', '-')}",
                 {"type": "overheat", "reading_id": key, "box_id": r["box_id"], "temp_dc": r["temp_dc"]},
                 cause=("sensors", f"reading/{key}"))
        yield


def process_order(ctx, m):
    """Take the money, write the invoice, complete the order.

    The worker trusts its own stores to know what is already done: it skips completed orders and reuses an
    existing invoice. It does NOT ask the payment company, so it can charge twice if a restore made the
    app forget the first charge. This is a common real-world weakness and it is left in on purpose.
    """
    oid = m["order_id"]
    order = ctx.get("orders", f"order/{oid}")
    if order is None:
        return "dropped: order does not exist"
    if order["status"] == "COMPLETED":
        return "skipped: already completed"
    invoices = ctx.list("files", f"invoices/{oid}/")
    if invoices:
        invoice_key, cause = invoices[0], ("queue", f"msg/process-{oid}")
    else:
        cap = ctx.capture(oid, order["amount"], order["customer_name"], cause=("queue", f"msg/process-{oid}"))
        yield
        invoice_key = f"invoices/{oid}/{cap['capture_id']}"
        ctx.put("files", invoice_key,
                {"invoice_id": f"INV-{cap['capture_id']}", "order_id": oid, "capture_id": cap["capture_id"],
                 "customer_name": order["customer_name"], "amount": order["amount"]},
                "invoice created", cause=("ledger", f"capture/{oid}/{cap['capture_id']}"))
        yield
        cause = ("files", invoice_key)
    ctx.put("orders", f"order/{oid}", {**order, "status": "COMPLETED", "invoice_key": invoice_key},
            "order completed", cause=cause)
    yield
    return "completed"


def handle_overheat(ctx, m):
    rid, box_id = m["reading_id"], m["box_id"]
    ctx.put("sensors", f"alert/{rid}",
            {"alert_id": rid, "reading_id": rid, "box_id": box_id, "temp_dc": m["temp_dc"]},
            "overheating alert saved", cause=("sensors", f"reading/{rid}"))
    yield
    box = ctx.get("orders", f"box/{box_id}")
    if box is None:
        return "alert saved, but the box does not exist"
    if box["status"] != "UNSAFE":
        ctx.put("orders", f"box/{box_id}", {**box, "status": "UNSAFE"},
                "box marked unsafe", cause=("sensors", f"alert/{rid}"))
        yield
    return "box unsafe"


REQUESTS = {"upload_prescription": upload_prescription, "checkout": checkout, "sensor_reading": sensor_reading}
MESSAGES = {"process_order": process_order, "overheat": handle_overheat}


def on_message(ctx, m):
    return MESSAGES[m["type"]](ctx, m)
