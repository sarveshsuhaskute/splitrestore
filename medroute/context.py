"""The only door between business logic and storage.

A backend implements: get(store, key), put(store, key, value), delete(store, key), list(store, prefix),
pay(payment) and capture(order_id, amount, customer_name). `record` receives every committed write.
"""


class Ctx:
    def __init__(self, backend, record=None):
        self.b = backend
        self.record = record or (lambda **kw: None)

    def get(self, store, key):
        return self.b.get(store, key)

    def list(self, store, prefix):
        return self.b.list(store, prefix)

    def put(self, store, key, value, event, cause=None):
        self.b.put(store, key, value)
        self.record(store=store, key=key, op="put", value=value, event=event, cause=cause)

    def send(self, key, body, cause=None):
        self.b.put("queue", key, body)
        self.record(store="queue", key=key, op="put", value=body, event="message queued", cause=cause)

    def ack(self, key):
        """Record that a message is finished. Real brokers delete it themselves."""
        self.record(store="queue", key=key, op="delete", value=None, event="message finished", cause=("queue", key))

    def pay(self, payment, cause=None):
        self.b.pay(payment)
        self.record(store="ledger", key=f"payment/{payment['order_id']}", op="put", value=payment,
                    event="payment succeeded", cause=cause)

    def capture(self, order_id, amount, customer_name, cause=None):
        cap = self.b.capture(order_id, amount, customer_name)
        self.record(store="ledger", key=f"capture/{order_id}/{cap['capture_id']}", op="put", value=cap,
                    event="money taken by payment company", cause=cause)
        return cap


def make_capture(order_id, amount, customer_name, already):
    """The payment company numbers its own charges."""
    return {"capture_id": f"CAP-{order_id}-{already + 1}", "order_id": order_id, "amount": amount,
            "customer_name": customer_name}


class MemoryBackend:
    """All stores as plain dicts. Used by the simulator and the fast engine."""

    def __init__(self, state=None):
        self.s = state or {k: {} for k in ("orders", "files", "sensors", "queue", "ledger")}

    def get(self, store, key):
        return self.s[store].get(key)

    def put(self, store, key, value):
        self.s[store][key] = value

    def delete(self, store, key):
        self.s[store].pop(key, None)

    def list(self, store, prefix):
        return sorted(k for k in self.s[store] if k.startswith(prefix))

    def pay(self, payment):
        self.s["ledger"][f"payment/{payment['order_id']}"] = payment

    def capture(self, order_id, amount, customer_name):
        cap = make_capture(order_id, amount, customer_name, len(self.list("ledger", f"capture/{order_id}/")))
        self.s["ledger"][f"capture/{order_id}/{cap['capture_id']}"] = cap
        return cap
