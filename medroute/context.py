"""The only door between business logic and storage.

A backend implements: get(store, key), put(store, key, value), delete(store, key), list(store, prefix),
put_many(store, items) in one transaction, pay(payment) and capture(order_id, amount, customer_name, key).
`record` receives a list of committed writes; the writes of one list were committed together.

`options` switches on standard protections that the app does not have by default:
  idempotency  every charge carries a key, and the payment company never charges the same key twice
  outbox       each job is noted in the same transaction as the data that needs it, until the job is done
"""
OPTIONS = ("idempotency", "outbox")


class Ctx:
    def __init__(self, backend, record=None, options=()):
        self.b = backend
        self.record = record or (lambda events: None)
        self.options = frozenset(options)
        if self.options - set(OPTIONS):
            raise ValueError(f"Unknown options: {sorted(self.options - set(OPTIONS))}")

    def get(self, store, key):
        return self.b.get(store, key)

    def list(self, store, prefix):
        return self.b.list(store, prefix)

    def put(self, store, key, value, event, cause=None):
        self.b.put(store, key, value)
        self.record([_event(store, key, value, event, cause)])

    def put_together(self, store, rows):
        """Several writes to ONE store in one transaction. Rows are (key, value, event, cause); value None deletes."""
        self.b.put_many(store, [(key, value) for key, value, _, _ in rows])
        self.record([_event(store, *r) for r in rows])

    def send(self, key, body, cause=None):
        # Recorded first: a fast worker could otherwise report the message as finished before it was recorded as queued.
        self.record([_event("queue", key, body, "message queued", cause)])
        self.b.put("queue", key, body)

    def ack(self, key):
        """Record that a message is finished. Real brokers delete it themselves."""
        self.record([_event("queue", key, None, "message finished", ("queue", key))])

    def pay(self, payment, cause=None):
        self.b.pay(payment)
        self.record([_event("ledger", f"payment/{payment['order_id']}", payment, "payment succeeded", cause)])

    def capture(self, order_id, amount, customer_name, cause=None):
        key = f"process-{order_id}" if "idempotency" in self.options else None
        cap = self.b.capture(order_id, amount, customer_name, key)
        self.record([_event("ledger", f"capture/{order_id}/{cap['capture_id']}", cap, "money taken by payment company", cause)])
        return cap


def _event(store, key, value, event, cause):
    return {"store": store, "key": key, "op": "delete" if value is None else "put", "value": value, "event": event,
            "cause": cause}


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

    def put_many(self, store, items):
        for key, value in items:
            if value is None:
                self.s[store].pop(key, None)
            else:
                self.s[store][key] = value

    def pay(self, payment):
        self.s["ledger"][f"payment/{payment['order_id']}"] = payment

    def capture(self, order_id, amount, customer_name, key=None):
        earlier = self.list("ledger", f"capture/{order_id}/")
        if key and earlier:  # one key per order, so an earlier charge of this order used the same key
            return self.s["ledger"][earlier[0]]
        cap = make_capture(order_id, amount, customer_name, len(earlier))
        self.s["ledger"][f"capture/{order_id}/{cap['capture_id']}"] = cap
        return cap
