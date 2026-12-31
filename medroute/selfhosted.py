"""PRIVATE style storage: PostgreSQL for orders and sensors, SeaweedFS (S3 API) for files, RabbitMQ for the queue."""
import json
import ssl
import threading
from urllib.parse import quote

import pika
import psycopg
from psycopg.rows import dict_row

from .clients import Ledger, Recorder, S3Files, app_options, ca_file, env, s3_client
from .context import Ctx

DATABASES = {"orders": "medroute_orders", "sensors": "medroute_sensors"}
BUCKET, BACKUP_BUCKET, QUEUE = "medroute-files", "medroute-backups", "medroute-work"

# kind -> (table, primary key column, columns)
TABLES = {
    "order": ("orders", "order_id", ("order_id", "box_id", "customer_name", "amount", "status", "prescription_key", "invoice_key")),
    "box": ("boxes", "box_id", ("box_id", "order_id", "customer_name", "status")),
    "reading": ("readings", "reading_id", ("reading_id", "box_id", "temp_dc")),
    "alert": ("alerts", "alert_id", ("alert_id", "reading_id", "box_id", "temp_dc")),
    "outbox": ("outbox", "outbox_id", ("outbox_id", "type", "order_id", "reading_id", "box_id", "temp_dc")),
}
KINDS = {"orders": ("order", "box", "outbox"), "sensors": ("reading", "alert", "outbox")}
INT = {"amount", "temp_dc"}


def schema(store):
    out = []
    for kind in KINDS[store]:
        table, pk, cols = TABLES[kind]
        body = ", ".join(f"{c} {'bigint' if c in INT else 'text'}{' primary key' if c == pk else ''}" for c in cols)
        out.append(f"create table if not exists {table} ({body})")
    return out


def pg_url(dsn, database):
    """Encrypted, and only to a server whose certificate and name are right."""
    return f"{dsn}/{database}?sslmode=verify-full&sslrootcert={quote(ca_file(), safe='')}"


def split(key):
    kind, ident = key.split("/", 1)
    return kind, ident


class PgStore:
    def __init__(self, dsn, store):
        self.dsn, self.store = pg_url(dsn, DATABASES[store]), store
        self._local = threading.local()

    @property
    def conn(self):
        c = getattr(self._local, "c", None)
        if c is None or c.closed or c.broken:
            c = self._local.c = psycopg.connect(self.dsn, autocommit=True, row_factory=dict_row, connect_timeout=30)
        return c

    def close(self):
        c = getattr(self._local, "c", None)
        if c:
            c.close()

    def get(self, key):
        kind, ident = split(key)
        table, pk, _ = TABLES[kind]
        row = self.conn.execute(f"select * from {table} where {pk} = %s", (ident,)).fetchone()
        return {k: v for k, v in row.items() if v is not None} if row else None

    def put_many(self, items):
        by_kind = {}
        for key, v in items:
            by_kind.setdefault(split(key)[0], []).append(v)
        with self.conn.cursor() as cur:
            for kind, rows in by_kind.items():
                table, pk, cols = TABLES[kind]
                sets = ", ".join(f"{c} = excluded.{c}" for c in cols if c != pk)
                cur.executemany(f"insert into {table} ({', '.join(cols)}) values ({', '.join(['%s'] * len(cols))}) "
                                f"on conflict ({pk}) do update set {sets}", [[v.get(c) for c in cols] for v in rows])

    def write_together(self, items):
        """One transaction. A value of None deletes the row."""
        with self.conn.transaction():
            for key, _ in (i for i in items if i[1] is None):
                kind, ident = split(key)
                table, pk, _ = TABLES[kind]
                self.conn.execute(f"delete from {table} where {pk} = %s", (ident,))
            self.put_many([i for i in items if i[1] is not None])

    def all(self):
        out = {}
        for kind in KINDS[self.store]:
            table, pk, _ = TABLES[kind]
            for row in self.conn.execute(f"select * from {table}"):
                out[f"{kind}/{row[pk]}"] = {k: v for k, v in row.items() if v is not None}
        return out


def rabbit(url):
    p = pika.URLParameters(url)
    if url.startswith("amqps:"):
        p.ssl_options = pika.SSLOptions(ssl.create_default_context(cafile=ca_file()), p.host)
    return pika.BlockingConnection(p)


class SelfHostedBackend:
    def __init__(self, dsn, s3_url, s3_key, s3_secret, rabbit_url, ledger_url):
        self.pg = {s: PgStore(dsn, s) for s in DATABASES}
        self.files = S3Files(s3_client(s3_url, s3_key, s3_secret), BUCKET)
        self.rabbit_url = rabbit_url
        self.ledger = Ledger(ledger_url, "medroute-private")
        self._local = threading.local()

    def get(self, store, key):
        if store == "files":
            return self.files.get(key)
        if store == "ledger":
            return self.ledger.records(key).get(key)
        return self.pg[store].get(key)

    def put(self, store, key, value):
        if store == "files":
            self.files.put(key, value)
        elif store == "queue":
            self.publish(key, value)
        else:
            self.pg[store].put_many([(key, value)])

    def put_many(self, store, items):
        self.pg[store].write_together(items)

    def _channel(self):
        ch = getattr(self._local, "ch", None)
        if ch is None or ch.is_closed:
            ch = self._local.ch = rabbit(self.rabbit_url).channel()
            ch.confirm_delivery()
        return ch

    def connect(self):
        """Open this thread's connections in advance. Stores that are down are tried again on first use."""
        try:
            for pg in self.pg.values():
                pg.conn
            self._channel()
        except Exception:  # also time-outs on an overloaded computer: this must never stop the app from starting
            pass

    def check(self):
        """Raises an error unless this thread can use both databases and the queue."""
        for store, pg in self.pg.items():
            pg.conn.execute(f"select 1 from {TABLES[KINDS[store][0]][0]} limit 1")
        self._channel()

    def publish(self, key, body):
        for attempt in (1, 2):
            try:
                self._channel().basic_publish("", QUEUE, json.dumps({"key": key, "body": body}).encode(),
                                 pika.BasicProperties(delivery_mode=2), mandatory=True)
                return
            except (pika.exceptions.AMQPConnectionError, pika.exceptions.ChannelClosed):
                self._local.ch = None
                if attempt == 2:
                    raise

    def list(self, store, prefix):
        if store == "files":
            return self.files.list(prefix)
        if store == "ledger":
            return sorted(self.ledger.records(prefix))
        return sorted(k for k in self.pg[store].all() if k.startswith(prefix))

    def pay(self, payment):
        self.ledger.pay(payment)

    def capture(self, *a):
        return self.ledger.capture(*a)


def backend_from_env():
    return SelfHostedBackend(env("SR_PG_DSN"), env("SR_S3_URL"), env("SR_S3_KEY"), env("SR_S3_SECRET"),
                             env("SR_RABBIT_URL"), env("SR_LEDGER_URL"))


def ctx_from_env():
    url = env("SR_RECORDER_URL", "")
    fixed = env("SR_APP_OPTIONS", "")  # on Kubernetes the protections are part of the configuration
    options = fixed.split(",") if fixed else app_options(url, "private")
    return Ctx(backend_from_env(), Recorder(url, "private"), options)
