"""PUBLIC style deployment on the AWS emulator: Lambda, DynamoDB, S3 and SQS."""
import json
import time
import uuid

from medroute.aws import BACKUP_BUCKET, BUCKET, QUEUE, TABLES, AwsBackend, client, from_item, to_item

from ..safety import UnsafeTarget, assert_emulator, assert_owned
from .base import PAGE, Deployment, wait_for


class PublicDeployment(Deployment):
    name = "public"
    labels = {"orders": "DynamoDB", "files": "S3", "sensors": "DynamoDB", "queue": "SQS"}
    bucket_backup = BACKUP_BUCKET

    def __init__(self):
        super().__init__()
        self.endpoint = self.env["SR_AWS_ENDPOINT"]
        self.lam = client("lambda", self.endpoint)
        self.backend = AwsBackend(self.endpoint, self.env["SR_LEDGER_URL"])
        self.ddb, self.sqs = self.backend.ddb, self.backend.sqs
        self._mapping = None

    def guard(self):
        assert_emulator(self.endpoint, client("sts", self.endpoint))
        for n in (*TABLES.values(), BUCKET, QUEUE):
            assert_owned(n)
        # The emulator accepts any key. Our own function must exist, otherwise this is somebody else's emulator.
        try:
            self.lam.get_function_configuration(FunctionName="medroute-worker")
        except self.lam.exceptions.ResourceNotFoundException:
            raise UnsafeTarget("Refusing to continue: this emulator does not contain MedRoute. Run `make infra` first")

    # ---- app ----
    @property
    def mapping(self):
        if not self._mapping:
            self._mapping = self.lam.list_event_source_mappings(FunctionName="medroute-worker")["EventSourceMappings"][0]["UUID"]
        return self._mapping

    def _trigger(self, enabled):
        want = "Enabled" if enabled else "Disabled"
        if self.lam.get_event_source_mapping(UUID=self.mapping)["State"] != want:
            self.lam.update_event_source_mapping(UUID=self.mapping, Enabled=enabled)
            wait_for(lambda: self.lam.get_event_source_mapping(UUID=self.mapping)["State"] == want, 180, f"trigger {want}")

    def halt(self):
        self._trigger(False)

    def restart(self):
        """A new environment value makes Lambda drop every warm container and start clean ones."""
        for fn in ("medroute-api", "medroute-worker"):
            env = self.lam.get_function_configuration(FunctionName=fn)["Environment"]["Variables"]
            self.lam.update_function_configuration(FunctionName=fn, Environment={
                "Variables": {**env, "GENERATION": uuid.uuid4().hex[:8]}})
            wait_for(lambda: self.lam.get_function_configuration(FunctionName=fn).get("LastUpdateStatus", "Successful")
                     == "Successful", 180, f"{fn} update")
        self.request("startup", None)  # sends open outbox jobs again if that protection is on
        self._trigger(True)

    def request(self, kind, body):
        r = self.lam.invoke(FunctionName="medroute-api", Payload=json.dumps({"kind": kind, "body": body}).encode())
        payload = r["Payload"].read()
        if r.get("FunctionError"):
            raise RuntimeError(f"Lambda error: {payload[:300]!r}")

    def _counts(self):
        a = self.sqs.get_queue_attributes(QueueUrl=self.backend.queue_url, AttributeNames=[
            "ApproximateNumberOfMessages", "ApproximateNumberOfMessagesNotVisible"])["Attributes"]
        return int(a["ApproximateNumberOfMessages"]), int(a["ApproximateNumberOfMessagesNotVisible"])

    def idle(self):
        return sum(self._counts()) == 0

    # ---- stores ----
    def _tables(self):
        return set(self.ddb.list_tables()["TableNames"])

    def _create_table(self, table):
        self.ddb.create_table(TableName=table, BillingMode="PAY_PER_REQUEST",
                              AttributeDefinitions=[{"AttributeName": "pk", "AttributeType": "S"}],
                              KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}])

    def _drop_table(self, table):
        self.ddb.delete_table(TableName=assert_owned(table))
        wait_for(lambda: table not in self._tables(), 180, f"{table} to be deleted")

    def reset(self):
        self.guard()
        self.wipe()
        for t in TABLES.values():
            self._create_table(t)

    def load(self, store, items):
        if store == "files":
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(12) as ex:
                list(ex.map(lambda kv: self.backend.files.put(*kv), items.items()))
        elif store == "queue":
            for k, v in items.items():
                self.backend.put("queue", k, v)
        else:
            rows = [{"PutRequest": {"Item": to_item(k, v)}} for k, v in items.items()]
            for i in range(0, len(rows), 25):
                pending = {TABLES[store]: rows[i:i + 25]}
                while pending:
                    pending = self.ddb.batch_write_item(RequestItems=pending).get("UnprocessedItems")

    def count(self, store):
        return self.ddb.scan(TableName=TABLES[store], Select="COUNT")["Count"]

    def pages(self, store):
        for page in self.ddb.get_paginator("scan").paginate(TableName=TABLES[store], ConsistentRead=True,
                                                            PaginationConfig={"PageSize": PAGE}):
            yield {i["pk"]["S"]: from_item(i) for i in page["Items"]}

    def backup(self, store, backup_id, seconds=0, method="snapshot"):
        if store == "files":
            return self.backup_files(backup_id, seconds)
        if method == "scan" and store in TABLES:
            return self.backup_scan(store, backup_id, seconds)
        if store == "queue":
            msgs = self.read("queue")
            self.put_backup(f"{backup_id}/queue", msgs)
            return len(msgs)
        arn = self.ddb.create_backup(TableName=TABLES[store], BackupName=f"{backup_id}-{store}")["BackupDetails"]["BackupArn"]
        wait_for(lambda: self.ddb.describe_backup(BackupArn=arn)["BackupDescription"]["BackupDetails"]["BackupStatus"]
                 == "AVAILABLE", 180, "table backup")
        time.sleep(seconds)  # the service copies in the background; the content is fixed when the backup starts
        self.put_backup(f"{backup_id}/{store}", {"arn": arn})
        return self.ddb.describe_backup(BackupArn=arn)["BackupDescription"].get("SourceTableDetails", {}).get("ItemCount")

    def wipe(self):
        self.guard()
        for t in TABLES.values():
            if t in self._tables():
                self._drop_table(t)
        self.empty_files()
        self.sqs.purge_queue(QueueUrl=self.backend.queue_url)

    def restore(self, store, backup_id):
        if store == "files":
            return self.restore_files(backup_id)
        if store == "queue":
            return self.load("queue", self.get_backup(f"{backup_id}/queue"))
        table, saved = TABLES[store], self.get_backup(f"{backup_id}/{store}")
        if "scan" in saved:
            self._create_table(table)
            return self.load(store, saved["scan"])
        self.ddb.restore_table_from_backup(TargetTableName=table, BackupArn=saved["arn"])
        wait_for(lambda: self.ddb.describe_table(TableName=table)["Table"]["TableStatus"] == "ACTIVE", 180, table)

    def read(self, store):
        if store == "files":
            return self.backend.files.all()
        if store in TABLES:
            return self.backend.scan(store)
        # Look at every queue message without removing it: receive, then make it visible again.
        want, seen, handles = sum(self._counts()), {}, []
        while len(seen) < want:
            got = self.sqs.receive_message(QueueUrl=self.backend.queue_url, MaxNumberOfMessages=10,
                                           VisibilityTimeout=30, WaitTimeSeconds=1).get("Messages", [])
            if not got:
                break
            for m in got:
                b = json.loads(m["Body"])
                seen[b["key"]] = b["body"]
                handles.append(m["ReceiptHandle"])
        for h in handles:
            self.sqs.change_message_visibility(QueueUrl=self.backend.queue_url, ReceiptHandle=h, VisibilityTimeout=0)
        return seen

    def drop_backup(self, backup_id):
        for s in TABLES:
            try:
                saved = self.get_backup(f"{backup_id}/{s}")
                if "arn" in saved:
                    self.ddb.delete_backup(BackupArn=saved["arn"])
            except self.backend.files.c.exceptions.NoSuchKey:
                pass
        super().drop_backup(backup_id)

    def store_health(self, store):
        if store in TABLES:
            t = self.ddb.describe_table(TableName=TABLES[store])["Table"]
            n = self.ddb.scan(TableName=TABLES[store], Select="COUNT")["Count"]
            return {"ok": t["TableStatus"] == "ACTIVE", "detail": f"{n} records"}
        if store == "files":
            return {"ok": True, "detail": f"{len(self.backend.files.list())} files"}
        a, b = self._counts()
        return {"ok": True, "detail": f"{a + b} messages waiting"}
