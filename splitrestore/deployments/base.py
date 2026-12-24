"""What the real engine needs from a deployment. Both deployments implement the same interface."""
import json
import os
import time
from abc import ABC, abstractmethod
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from medroute.context import Ctx
from medroute.http import call

from ..config import ROOT
from ..safety import assert_owned
from ..vault import Vault


PAGE = 10  # rows per page of a naive export


def local_env():
    """Settings for programs started on the Mac itself. Containers get theirs from compose.yaml."""
    f = ROOT / ".env"
    pw = dict(line.split("=", 1) for line in f.read_text().split() if "=" in line) if f.exists() else {}
    defaults = {
        "SR_AWS_ENDPOINT": "http://127.0.0.1:47566",
        "SR_LEDGER_URL": "http://127.0.0.1:47100",
        "SR_RECORDER_URL": "http://127.0.0.1:47101",
        "SR_PG_DSN": f"postgresql://medroute:{pw.get('POSTGRES_PASSWORD', '')}@127.0.0.1:47432",
        "SR_S3_URL": "https://127.0.0.1:47333",
        "SR_S3_KEY": pw.get("S3_KEY", ""),
        "SR_S3_SECRET": pw.get("S3_SECRET", ""),
        "SR_RABBIT_URL": f"amqps://medroute:{pw.get('RABBITMQ_PASSWORD', '')}@127.0.0.1:47672/%2F",
        "SR_PRIVATE_API": "http://127.0.0.1:47200",
        "SR_PRIVATE_WORKERS": "http://127.0.0.1:47201,http://127.0.0.1:47202",
    }
    defaults |= {"SR_BACKUP_KEY": pw.get("BACKUP_KEY", ""), "SR_CA_FILE": str(ROOT / "var" / "ca.crt")}
    out = {k: os.environ.get(k, v) for k, v in defaults.items()}
    os.environ.setdefault("SR_CA_FILE", out["SR_CA_FILE"])
    return out


def wait_for(fn, timeout, what, every=0.05):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        v = fn()
        if v:
            return v
        time.sleep(every)
    raise TimeoutError(f"Timed out after {timeout}s waiting for {what}")


class Deployment(ABC):
    name = ""
    labels: dict  # store -> technology name

    def __init__(self):
        self.env = local_env()
        self.recorder = self.env["SR_RECORDER_URL"]
        self._vault = None

    # ---- app ----
    @abstractmethod
    def halt(self): """Stop the app: no request and no message is processed any more."""
    @abstractmethod
    def restart(self): """Start fresh app processes and wait until they are ready."""
    @abstractmethod
    def request(self, kind, body): """Send one customer or sensor request to the running app."""
    @abstractmethod
    def idle(self) -> bool: """True when no message is waiting or being processed."""

    # ---- stores ----
    @abstractmethod
    def reset(self): """Create the stores if needed and empty them."""
    @abstractmethod
    def load(self, store, items: dict): """Write many records into one store."""
    @abstractmethod
    def backup(self, store, backup_id, seconds=0, method="snapshot") -> int:
        """Take a real backup and return the number of records.

        `seconds` stretches the copy to at least this long, like a large store or a speed limit would.
        `method` is "snapshot" (the store's own consistent backup) or "scan" (reading the rows page by page)."""
    @abstractmethod
    def pages(self, store): """Yield the rows of a database store page by page, each page as it is at that moment."""
    @abstractmethod
    def wipe(self): """Destroy orders, files, sensors and queue. The ledger and the backups stay."""
    @abstractmethod
    def restore(self, store, backup_id): """Bring one store back from its backup."""
    @abstractmethod
    def read(self, store) -> dict: """All records of one store."""
    @abstractmethod
    def store_health(self, store) -> dict: """{"ok": bool, "detail": str}"""

    def ctx(self):
        return Ctx(self.backend)

    def set_options(self, options):
        """Protections that the app reads at its next start."""
        self.options = sorted(options)
        call("POST", f"{self.recorder}/options/{self.name}", {"options": self.options})

    def remove(self, store, keys):
        """Delete records, for example outbox notes of finished jobs."""
        keys = list(keys)
        for i in range(0, len(keys), 25):
            self.backend.put_many(store, [(k, None) for k in keys[i:i + 25]])

    def settle(self, timeout=240):
        """Wait until the app is idle. Two quiet checks in a row avoid reading between two messages."""
        quiet = 0

        def check():
            nonlocal quiet
            quiet = quiet + 1 if self.idle() else 0
            return quiet >= 3
        wait_for(check, timeout, f"{self.name} app to become idle", every=0.1)

    def snapshot(self):
        stores = ("orders", "files", "sensors", "queue")
        with ThreadPoolExecutor(4) as ex:
            out = dict(zip(stores, ex.map(self.read, stores)))
        out["ledger"] = self.backend.ledger.records()
        return out

    def health(self):
        out = {}
        for s in ("orders", "files", "sensors", "queue"):
            try:
                out[s] = {"technology": self.labels[s], **self.store_health(s)}
            except Exception as e:
                gone = any(x in str(e) for x in ("NOT_FOUND", "does not exist", "ResourceNotFound", "NoSuchBucket"))
                detail = "Does not exist any more" if gone else f"Does not answer ({type(e).__name__})"
                out[s] = {"technology": self.labels[s], "ok": False, "detail": detail}
        try:
            call("GET", f"{self.env['SR_LEDGER_URL']}/health", timeout=10)
            out["ledger"] = {"technology": "PayBank (external)", "ok": True,
                             "detail": f"{len(self.backend.ledger.records())} records"}
        except Exception as e:
            out["ledger"] = {"technology": "PayBank (external)", "ok": False, "detail": str(e)[:160]}
        return out

    # ---- backups: encrypted before they are stored, in a bucket that the app cannot read ----
    @property
    def vault(self):
        if self._vault is None:
            self._vault = Vault(self.env["SR_BACKUP_KEY"])
        return self._vault

    def _store_sealed(self, key, data):
        self.backend.files.c.put_object(Bucket=self.bucket_backup, Key=key, Body=self.vault.seal(key, data))

    def _read_sealed(self, key):
        return self.vault.open(key, self.backend.files.c.get_object(Bucket=self.bucket_backup, Key=key)["Body"].read())

    # ---- files: the same S3 code serves both deployments ----
    @staticmethod
    def pace(items, seconds, total=None):
        """Yield the items evenly spread over this many seconds."""
        total, t0 = total or len(items), time.monotonic()
        for i, item in enumerate(items):
            # The store may grow meanwhile: extra items must not make the backup longer than asked for
            time.sleep(max(0, t0 + min(1, i / max(1, total)) * seconds - time.monotonic()))
            yield item
        time.sleep(max(0, t0 + seconds - time.monotonic()))

    def backup_scan(self, store, backup_id, seconds):
        """A naive export: read page by page while customers keep writing. Many home-made backup scripts do this."""
        rows = {}
        for page in self.pace(self.pages(store), seconds, total=max(1, self.count(store) // PAGE)):
            rows.update(page)
        self.put_backup(f"{backup_id}/{store}", {"scan": rows})
        return len(rows)

    def backup_files(self, backup_id, seconds=0):
        src = self.backend.files
        assert_owned(self.bucket_backup)
        keys = src.list()

        def copy(k):
            data = src.c.get_object(Bucket=src.bucket, Key=f"{k}.json")["Body"].read()
            self._store_sealed(f"{backup_id}/files/{k}.json", data)
        if seconds:
            for k in self.pace(keys, seconds):
                copy(k)
        else:
            with ThreadPoolExecutor(12) as ex:
                list(ex.map(copy, keys))
        self.put_backup(f"{backup_id}/files.manifest", {"keys": keys})
        return len(keys)

    def restore_files(self, backup_id):
        dst = self.backend.files
        keys = self.get_backup(f"{backup_id}/files.manifest")["keys"]
        copy = lambda k: dst.c.put_object(Bucket=dst.bucket, Key=f"{k}.json", ContentType="application/json",
                                          Body=self._read_sealed(f"{backup_id}/files/{k}.json"))
        with ThreadPoolExecutor(12) as ex:
            list(ex.map(copy, keys))

    def empty_files(self):
        f = self.backend.files
        assert_owned(f.bucket)
        with ThreadPoolExecutor(12) as ex:
            list(ex.map(f.delete, f.list()))

    def put_backup(self, key, obj):
        self._store_sealed(key, json.dumps(obj).encode())

    def get_backup(self, key):
        return json.loads(self._read_sealed(key))

    def drop_backup(self, backup_id):
        """Remove one finished experiment's own backup so that disks do not fill up."""
        c, b = self.backend.files.c, assert_owned(self.bucket_backup)
        keys = [o["Key"] for p in c.get_paginator("list_objects_v2").paginate(Bucket=b, Prefix=f"{backup_id}/")
                for o in p.get("Contents", [])]
        with ThreadPoolExecutor(12) as ex:
            list(ex.map(lambda k: c.delete_object(Bucket=b, Key=k), keys))
