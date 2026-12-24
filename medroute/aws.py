"""PUBLIC style storage: DynamoDB for orders and sensors, S3 for files, SQS for the queue."""
import json

import boto3
from botocore.config import Config

from .clients import Ledger, Recorder, S3Files, app_options, env, s3_client
from .context import Ctx

TABLES = {"orders": "medroute-orders", "sensors": "medroute-sensors"}
BUCKET, BACKUP_BUCKET, QUEUE = "medroute-files", "medroute-backups", "medroute-work"
KEYS = {"aws_access_key_id": "test", "aws_secret_access_key": "test"}  # the emulator accepts any value


def client(service, endpoint):
    """The endpoint and the dummy keys are always explicit, so real AWS credentials can never be picked up."""
    return boto3.client(service, endpoint_url=endpoint, region_name="us-east-1",
                        config=Config(max_pool_connections=32), **KEYS)


def to_item(key, value):
    return {"pk": {"S": key}, **{k: {"N": str(v)} if isinstance(v, int) else {"S": v} for k, v in value.items()}}


def from_item(item):
    return {k: int(v["N"]) if "N" in v else v["S"] for k, v in item.items() if k != "pk"}


class AwsBackend:
    def __init__(self, endpoint, ledger_url):
        self.ddb, self.sqs = client("dynamodb", endpoint), client("sqs", endpoint)
        self.files = S3Files(s3_client(endpoint, "test", "test"), BUCKET)
        self.ledger = Ledger(ledger_url, "medroute-public")
        self._queue_url = None

    @property
    def queue_url(self):
        if not self._queue_url:
            self._queue_url = self.sqs.get_queue_url(QueueName=QUEUE)["QueueUrl"]
        return self._queue_url

    def get(self, store, key):
        if store == "files":
            return self.files.get(key)
        if store == "ledger":
            return self.ledger.records(key).get(key)
        item = self.ddb.get_item(TableName=TABLES[store], Key={"pk": {"S": key}}, ConsistentRead=True).get("Item")
        return from_item(item) if item else None

    def put(self, store, key, value):
        if store == "files":
            self.files.put(key, value)
        elif store == "queue":
            self.sqs.send_message(QueueUrl=self.queue_url, MessageBody=json.dumps({"key": key, "body": value}))
        else:
            self.ddb.put_item(TableName=TABLES[store], Item=to_item(key, value))

    def put_many(self, store, items):
        """One DynamoDB transaction."""
        if len(items) == 1 and items[0][1] is not None:
            return self.put(store, *items[0])
        t = TABLES[store]
        self.ddb.transact_write_items(TransactItems=[
            {"Delete": {"TableName": t, "Key": {"pk": {"S": k}}}} if v is None else
            {"Put": {"TableName": t, "Item": to_item(k, v)}} for k, v in items])

    def list(self, store, prefix):
        if store == "files":
            return self.files.list(prefix)
        if store == "ledger":
            return sorted(self.ledger.records(prefix))
        return sorted(k for k in self.scan(store) if k.startswith(prefix))

    def scan(self, store):
        out = {}
        for page in self.ddb.get_paginator("scan").paginate(TableName=TABLES[store], ConsistentRead=True):
            for item in page["Items"]:
                out[item["pk"]["S"]] = from_item(item)
        return out

    def pay(self, payment):
        self.ledger.pay(payment)

    def capture(self, *a):
        return self.ledger.capture(*a)


_ctx = None


def lambda_ctx():
    """One context per Lambda environment, reused by warm invocations."""
    global _ctx
    if _ctx is None:
        _ctx = Ctx(AwsBackend(env("SR_AWS_ENDPOINT"), env("SR_LEDGER_URL")),
                   Recorder(env("SR_RECORDER_URL", ""), "public"), app_options(env("SR_RECORDER_URL", ""), "public"))
    return _ctx
