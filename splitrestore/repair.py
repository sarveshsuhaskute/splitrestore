"""Optional repair step: runs after the stores are restored and before the app restarts.

It uses only records that really exist after a restore: the surviving payment ledger and the restored
stores. It cannot bring back a prescription file or a temperature reading that no backup contains.
"""
from medroute.handlers import HOT_LIMIT_DC


def repair(ctx, detail="full") -> list[str]:
    """`detail` says what the payment company stores: "full" includes customer name and box number,
    "minimal" only the order number and the amount."""
    done = []
    captures = {}
    for key in ctx.list("ledger", "capture/"):
        captures.setdefault(key.split("/")[1], key)

    # 1. Rebuild orders and boxes that the payment company still knows about.
    for key in ctx.list("ledger", "payment/"):
        p = ctx.get("ledger", key)
        if detail == "minimal":
            p = {"order_id": p["order_id"], "amount": p["amount"], "box_id": "", "customer_name": ""}
        oid, box_id = p["order_id"], p["box_id"]
        if ctx.get("orders", f"order/{oid}") is None:
            ctx.put("orders", f"order/{oid}",
                    {"order_id": oid, "box_id": box_id, "customer_name": p["customer_name"], "amount": p["amount"],
                     "status": "PAID", "prescription_key": f"prescriptions/{oid}"},
                    "order rebuilt from payment ledger", cause=("ledger", key))
            done.append(f"Rebuilt order {oid} from the payment ledger")
        if box_id and ctx.get("orders", f"box/{box_id}") is None:
            ctx.put("orders", f"box/{box_id}",
                    {"box_id": box_id, "order_id": oid, "customer_name": p["customer_name"], "status": "SAFE"},
                    "box rebuilt from payment ledger", cause=("orders", f"order/{oid}"))
            done.append(f"Rebuilt box {box_id}")

    # 2. Finish paid orders. If money was already taken, reuse that charge instead of charging again.
    for key in ctx.list("orders", "order/"):
        o = ctx.get("orders", key)
        oid = o["order_id"]
        invoices = ctx.list("files", f"invoices/{oid}/")
        if not invoices and oid in captures:
            cap = ctx.get("ledger", captures[oid])
            inv = f"invoices/{oid}/{cap['capture_id']}"
            ctx.put("files", inv, {"invoice_id": f"INV-{cap['capture_id']}", "order_id": oid,
                                   "capture_id": cap["capture_id"], "customer_name": o["customer_name"],
                                   "amount": o["amount"]}, "invoice rebuilt", cause=("ledger", captures[oid]))
            done.append(f"Rebuilt the invoice of order {oid}")
            invoices = [inv]
        if o["status"] == "PAID" and invoices:
            ctx.put("orders", key, {**o, "status": "COMPLETED", "invoice_key": invoices[0]},
                    "order completed by repair", cause=("files", invoices[0]))
            done.append(f"Completed order {oid}")
        elif o["status"] == "PAID":
            ctx.send(f"msg/process-{oid}", {"type": "process_order", "order_id": oid}, cause=("orders", key))
            done.append(f"Queued order {oid} for processing again")

    # 3. Check every surviving reading and alert again.
    alerts = set(ctx.list("sensors", "alert/"))
    for key in ctx.list("sensors", "reading/"):
        r = ctx.get("sensors", key)
        if r["temp_dc"] > HOT_LIMIT_DC and f"alert/{r['reading_id']}" not in alerts:
            ctx.put("sensors", f"alert/{r['reading_id']}",
                    {"alert_id": r["reading_id"], "reading_id": r["reading_id"], "box_id": r["box_id"],
                     "temp_dc": r["temp_dc"]}, "alert rebuilt", cause=("sensors", key))
            alerts.add(f"alert/{r['reading_id']}")
            done.append(f"Rebuilt the alert for reading {r['reading_id']}")
    for box_id in sorted({ctx.get("sensors", a)["box_id"] for a in alerts}):
        box = ctx.get("orders", f"box/{box_id}")
        if box and box["status"] != "UNSAFE":
            ctx.put("orders", f"box/{box_id}", {**box, "status": "UNSAFE"}, "box marked unsafe by repair")
            done.append(f"Marked box {box_id} unsafe")
    return done
