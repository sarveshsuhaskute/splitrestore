"""Key layout shared by every store implementation. All values are flat dicts of str and int."""

STORES = ("orders", "files", "sensors", "queue")  # wiped by a disaster
EXTERNAL = "ledger"  # another company's system: never wiped

PREFIXES = {
    "order/": "order",
    "box/": "box",
    "prescriptions/": "prescription",
    "invoices/": "invoice",
    "reading/": "reading",
    "alert/": "alert",
    "msg/": "message",
    "outbox/": "outbox",
    "payment/": "payment",
    "capture/": "capture",
}

STORE_OF = {
    "order": "orders", "box": "orders", "prescription": "files", "invoice": "files",
    "reading": "sensors", "alert": "sensors", "message": "queue", "payment": "ledger", "capture": "ledger",
}


def entity_of(key: str) -> str:
    return PREFIXES[key[: key.index("/") + 1]]
