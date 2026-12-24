"""PRIVATE style deployment: PostgreSQL, SeaweedFS, RabbitMQ and app containers."""
import base64
import http.client
import json
from concurrent.futures import ThreadPoolExecutor

import psycopg
from psycopg import sql

from medroute.http import call
from medroute.selfhosted import (BACKUP_BUCKET, BUCKET, DATABASES, KINDS, QUEUE, TABLES, SelfHostedBackend, pg_url,
                                 rabbit, schema)

from ..safety import assert_local, assert_own_postgres, assert_owned
from .base import PAGE, Deployment, wait_for


class PrivateDeployment(Deployment):
    name = "private"
    labels = {"orders": "PostgreSQL", "files": "SeaweedFS (S3)", "sensors": "PostgreSQL", "queue": "RabbitMQ"}
    bucket_backup = BACKUP_BUCKET

    def __init__(self):
        super().__init__()
        e = self.env
        self.dsn, self.api = e["SR_PG_DSN"], e["SR_PRIVATE_API"]
        self.workers = e["SR_PRIVATE_WORKERS"].split(",")
        self.backend = SelfHostedBackend(self.dsn, e["SR_S3_URL"], e["SR_S3_KEY"], e["SR_S3_SECRET"],
                                         e["SR_RABBIT_URL"], e["SR_LEDGER_URL"])

    def guard(self):
        for url in (self.dsn, self.env["SR_S3_URL"], self.env["SR_RABBIT_URL"], self.api, *self.workers):
            assert_local(url)
        for n in (*DATABASES.values(), BUCKET, QUEUE):
            assert_owned(n)
        # SeaweedFS and RabbitMQ accept only this project's random passwords, so signing in proves who they are.
        with self.admin() as c:
            assert_own_postgres(c)

    def admin(self):
        return psycopg.connect(pg_url(self.dsn, "medroute"), autocommit=True, connect_timeout=30)

    # ---- app ----
    def _status(self, url):
        try:
            return call("GET", f"{url}/status", timeout=3)
        except (OSError, RuntimeError, http.client.HTTPException):
            return None

    def halt(self):
        wait_for(lambda: all(self._status(u) for u in (self.api, *self.workers)), 180, "app containers to answer")
        for u in (self.api, *self.workers):
            call("POST", f"{u}/halt", {})
        wait_for(lambda: all((s := self._status(u)) and not s["connected"] and not s["in_flight"] for u in self.workers),
                 180, "workers to stop")

    def restart(self):
        old = {u: wait_for(lambda: self._status(u), 180, u)["boot"] for u in (self.api, *self.workers)}
        for u in old:
            try:
                call("POST", f"{u}/restart", {})
            except (OSError, http.client.HTTPException):
                pass  # the process may exit before its answer arrives; the new boot id is what counts

        def ready():
            st = {u: self._status(u) for u in old}
            return all(s and s["boot"] != old[u] and s.get("connected", True) for u, s in st.items())
        wait_for(ready, 180, "app containers to restart")

    def request(self, kind, body):
        call("POST", f"{self.api}/requests/{kind}", body, timeout=30)

    def _ready_messages(self):
        conn = rabbit(self.env["SR_RABBIT_URL"])
        try:
            return conn.channel().queue_declare(QUEUE, passive=True).method.message_count
        finally:
            conn.close()

    def idle(self):
        busy = [s for u in self.workers if (s := self._status(u)) is None or s["in_flight"] or not s["connected"]]
        return not busy and self._ready_messages() == 0

    # ---- stores ----
    def _create_db(self, store):
        self._ensure(store)
        for stmt in ("create schema if not exists public", *schema(store)):
            self.backend.pg[store].conn.execute(stmt)

    def _drop_db(self, store):
        """Destroy every table of this database. The empty database shell stays: dropping it as well would force
        PostgreSQL to flush all of its data to disk each time, without destroying anything more."""
        assert_owned(DATABASES[store])
        self._ensure(store)
        self.backend.pg[store].conn.execute("drop schema if exists public cascade")

    def _ensure(self, store):
        with self.admin() as c:
            if not c.execute("select 1 from pg_database where datname = %s", (DATABASES[store],)).fetchone():
                c.execute(sql.SQL("create database {}").format(sql.Identifier(DATABASES[store])))

    def _create_queue(self):
        conn = rabbit(self.env["SR_RABBIT_URL"])
        conn.channel().queue_declare(QUEUE, durable=True)
        conn.close()

    def reset(self):
        self.guard()
        c = self.backend.files.c
        have = {b["Name"] for b in c.list_buckets()["Buckets"]}
        for b in (BUCKET, BACKUP_BUCKET):
            if b not in have:
                c.create_bucket(Bucket=b)
        self.wipe()
        for s in DATABASES:
            self._create_db(s)
        self._create_queue()

    def load(self, store, items):
        if store == "files":
            with ThreadPoolExecutor(12) as ex:
                list(ex.map(lambda kv: self.backend.files.put(*kv), items.items()))
        elif store == "queue":
            for k, v in items.items():
                self.backend.publish(k, v)
        else:
            self.backend.pg[store].put_many(items.items())

    def count(self, store):
        return sum(self.backend.pg[store].conn.execute(f"select count(*) as n from {TABLES[k][0]}").fetchone()["n"]
                   for k in KINDS[store])

    def pages(self, store):
        for kind in KINDS[store]:
            table, pk, _ = TABLES[kind]
            last = ""
            while rows := self.backend.pg[store].conn.execute(
                    f"select * from {table} where {pk} > %s order by {pk} limit {PAGE}", (last,)).fetchall():
                yield {f"{kind}/{r[pk]}": {k: v for k, v in r.items() if v is not None} for r in rows}
                last = rows[-1][pk]

    def backup(self, store, backup_id, seconds=0, method="snapshot"):
        if store == "files":
            return self.backup_files(backup_id, seconds)
        if method == "scan" and store in DATABASES:
            return self.backup_scan(store, backup_id, seconds)
        if store == "queue":
            msgs = self.read("queue")
            self.put_backup(f"{backup_id}/queue", msgs)
            return len(msgs)
        # One repeatable-read transaction: all tables of this database are saved as of the same instant.
        dump, n = {}, 0
        with psycopg.connect(pg_url(self.dsn, DATABASES[store]), connect_timeout=30) as c:
            c.execute("set transaction isolation level repeatable read, read only")
            for kind in self.pace(KINDS[store], seconds):
                table = TABLES[kind][0]
                n += c.execute(f"select count(*) from {table}").fetchone()[0]
                with c.cursor().copy(f"copy {table} to stdout") as cp:
                    dump[table] = base64.b64encode(b"".join(bytes(b) for b in cp)).decode()
        self.put_backup(f"{backup_id}/{store}", dump)
        return n

    def wipe(self):
        self.guard()
        for s in DATABASES:
            self._drop_db(s)
        self.empty_files()
        conn = rabbit(self.env["SR_RABBIT_URL"])
        conn.channel().queue_delete(QUEUE)
        conn.close()
        self.backend._local.ch = None

    def restore(self, store, backup_id):
        if store == "files":
            return self.restore_files(backup_id)
        if store == "queue":
            self._create_queue()
            return self.load("queue", self.get_backup(f"{backup_id}/queue"))
        self._create_db(store)
        saved = self.get_backup(f"{backup_id}/{store}")
        if "scan" in saved:
            return self.load(store, saved["scan"])
        with psycopg.connect(pg_url(self.dsn, DATABASES[store]), connect_timeout=30) as c:
            for table, data in saved.items():
                with c.cursor().copy(f"copy {table} from stdin") as cp:
                    cp.write(base64.b64decode(data))

    def prepare_unsaved_queue(self):
        self._create_queue()

    def read(self, store):
        if store == "files":
            return self.backend.files.all()
        if store in DATABASES:
            return self.backend.pg[store].all()
        # Take every message without acknowledging it. Closing the channel puts them all back.
        conn, out = rabbit(self.env["SR_RABBIT_URL"]), {}
        ch = conn.channel()
        while True:
            method, _, body = ch.basic_get(QUEUE)
            if not method:
                break
            m = json.loads(body)
            out[m["key"]] = m["body"]
        conn.close()
        return out

    def store_health(self, store):
        if store in DATABASES:
            return {"ok": True, "detail": f"{len(self.backend.pg[store].all())} records"}
        if store == "files":
            self.backend.files.c.head_bucket(Bucket=BUCKET)
            return {"ok": True, "detail": f"{len(self.backend.files.list())} files"}
        return {"ok": True, "detail": f"{self._ready_messages()} messages waiting"}
