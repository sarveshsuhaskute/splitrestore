"""PayBank: a stand-in for an EXTERNAL payment company.

It has its own container and volume. There is deliberately no way to delete anything. A merchant that
starts over opens a new account; the old one is kept.
"""
import json
import os
import sqlite3
import threading

from fastapi import FastAPI

from .context import make_capture

app = FastAPI(title="PayBank (simulated external company)")
lock = threading.Lock()
os.makedirs("/data", exist_ok=True) if os.environ.get("LEDGER_DB", "").startswith("/data") else None
db = sqlite3.connect(os.environ.get("LEDGER_DB", ":memory:"), check_same_thread=False, isolation_level=None)
db.executescript("""
pragma journal_mode=wal; pragma synchronous=normal;
create table if not exists accounts(name text, id integer primary key autoincrement);
create table if not exists records(account integer, key text, value text, primary key(account, key));
create table if not exists idempotency(account integer, key text, record text, primary key(account, key));
""")


def current(name):
    row = db.execute("select max(id) from accounts where name=?", (name,)).fetchone()
    return row[0] or db.execute("insert into accounts(name) values(?)", (name,)).lastrowid


@app.get("/health")
def health():
    return {"ok": True}


@app.post("/accounts/{name}/rotate")
def rotate(name: str):
    with lock:
        return {"account": db.execute("insert into accounts(name) values(?)", (name,)).lastrowid}


@app.post("/accounts/{name}/payments")
def pay(name: str, payment: dict):
    with lock:
        db.execute("insert or replace into records values(?,?,?)",
                   (current(name), f"payment/{payment['order_id']}", json.dumps(payment)))
    return {"ok": True}


@app.post("/accounts/{name}/captures")
def capture(name: str, r: dict):
    """Takes the money. Without an idempotency key, asking twice charges twice, like many real payment APIs.
    With a key, the second request returns the first charge."""
    key = r.get("idempotency_key")
    with lock:
        acc = current(name)
        if key:
            seen = db.execute("select value from idempotency i join records r on r.account = i.account and r.key = i.record "
                              "where i.account=? and i.key=?", (acc, key)).fetchone()
            if seen:
                return json.loads(seen[0])
        prefix = f"capture/{r['order_id']}/"
        n = db.execute("select count(*) from records where account=? and key >= ? and key < ?",
                       (acc, prefix, prefix + "\x7f")).fetchone()[0]
        cap = make_capture(r["order_id"], r["amount"], r["customer_name"], n)
        db.execute("insert into records values(?,?,?)", (acc, prefix + cap["capture_id"], json.dumps(cap)))
        if key:
            db.execute("insert into idempotency values(?,?,?)", (acc, key, prefix + cap["capture_id"]))
    return cap


@app.get("/accounts/{name}/records")
def records(name: str, prefix: str = ""):
    with lock:
        rows = db.execute("select key, value from records where account=? and key >= ? and key < ? order by key",
                          (current(name), prefix, prefix + "\x7f")).fetchall()
    return {k: json.loads(v) for k, v in rows}
