"""MedRoute business logic: one copy of the code for every deployment.

Each handler is a generator that yields after each committed write. The simulator puts virtual delays
at those points; Lambda and the worker containers simply run the generator to the end with `run`.

`ctx` offers get/put/list/send plus pay/capture, which call the external payment company.
Every write names the earlier write that caused it, so that damage can be traced later.
"""

QUICK = "quick"  # yielded by extra steps of optional protections, so that they do not shift the simulated traffic
HOT_LIMIT_DC = 80  # medicines must stay at or below 8.0 C; temperatures are stored in tenths of a degree


def run(gen):
    result = None
    while True:
        try:
            next(gen)
        except StopIteration as stop:
            result = stop.value
            return result


def with_job(ctx, row, job_id, job):
    """The data row, plus its outbox note if the outbox is switched on. Both are written in one transaction."""
    if "outbox" not in ctx.options:
        return [row]
    return [row, (f"outbox/{job_id}", {"outbox_id": job_id, **job}, "job noted in outbox", None)]


def job_done(ctx, store, job_id):
    if "outbox" in ctx.options and ctx.get(store, f"outbox/{job_id}"):
        ctx.put_together(store, [(f"outbox/{job_id}", None, "job removed from outbox", (store, f"outbox/{job_id}"))])
        return True
    return False


def relay(ctx) -> int:
    """Runs when the app starts: every job still noted in an outbox is queued again."""
    n = 0
    for store in ("orders", "sensors"):
        for key in ctx.list(store, "outbox/"):
            job = dict(ctx.get(store, key))
            ctx.send(f"msg/{job.pop('outbox_id')}", job, cause=(store, key))
            n += 1
    return n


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
    job = {"type": "process_order", "order_id": oid}
    row = (f"order/{oid}", {"order_id": oid, "box_id": box_id, "customer_name": r["customer_name"], "amount": r["amount"],
                            "status": "PAID", "prescription_key": rx}, "order created", ("ledger", f"payment/{oid}"))
    ctx.put_together("orders", with_job(ctx, row, f"process-{oid}", job))
    yield
    ctx.put("orders", f"box/{box_id}",
            {"box_id": box_id, "order_id": oid, "customer_name": r["customer_name"], "status": "SAFE"},
            "box assigned", cause=("orders", f"order/{oid}"))
    yield
    ctx.send(f"msg/process-{oid}", job, cause=("orders", f"order/{oid}"))
    yield


def sensor_reading(ctx, r):
    key = f"{r['box_id']}/{r['n']:04d}"
    row = (f"reading/{key}", {"reading_id": key, "box_id": r["box_id"], "temp_dc": r["temp_dc"]},
           "temperature reading saved", ("orders", f"box/{r['box_id']}"))
    hot = r["temp_dc"] > HOT_LIMIT_DC
    job_id = f"overheat-{key.replace('/', '-')}"
    job = {"type": "overheat", "reading_id": key, "box_id": r["box_id"], "temp_dc": r["temp_dc"]}
    ctx.put_together("sensors", with_job(ctx, row, job_id, job) if hot else [row])
    yield
    if hot:
        ctx.send(f"msg/{job_id}", job, cause=("sensors", f"reading/{key}"))
        yield


def process_order(ctx, m):
    """Take the money, write the invoice, complete the order.

    The worker trusts its own stores to know what is already done: it skips completed orders and reuses an
    existing invoice. It does NOT ask the payment company, so it can charge twice if a restore made the
    app forget the first charge. This is a common real-world weakness and it is left in on purpose. The option
    "idempotency" removes it.
    """
    oid = m["order_id"]
    order = ctx.get("orders", f"order/{oid}")
    if order is None:
        return "dropped: order does not exist"
    if order["status"] == "COMPLETED":
        job_done(ctx, "orders", f"process-{oid}")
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
    rows = [(f"order/{oid}", {**order, "status": "COMPLETED", "invoice_key": invoice_key}, "order completed", cause)]
    if "outbox" in ctx.options:
        rows.append((f"outbox/process-{oid}", None, "job removed from outbox", ("orders", f"order/{oid}")))
    ctx.put_together("orders", rows)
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
    if job_done(ctx, "sensors", f"overheat-{rid.replace('/', '-')}"):
        yield QUICK
    return "box unsafe"


REQUESTS = {"upload_prescription": upload_prescription, "checkout": checkout, "sensor_reading": sensor_reading}
MESSAGES = {"process_order": process_order, "overheat": handle_overheat}


def on_message(ctx, m):
    return MESSAGES[m["type"]](ctx, m)
