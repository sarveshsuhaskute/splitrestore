"""Clients shared by both deployments: the external payment company, the event recorder and S3 files."""
import json
import os
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote

from .http import call


class Ledger:
    """The external payment company. Every experiment uses a new merchant account; nothing is ever deleted."""

    def __init__(self, url, account):
        self.base = f"{url}/accounts/{account}"

    def pay(self, payment):
        call("POST", f"{self.base}/payments", payment)

    def capture(self, order_id, amount, customer_name):
        return call("POST", f"{self.base}/captures",
                    {"order_id": order_id, "amount": amount, "customer_name": customer_name})

    def records(self, prefix=""):
        return call("GET", f"{self.base}/records?prefix={quote(prefix)}")

    def new_account(self):
        return call("POST", f"{self.base}/rotate", {})["account"]


class Recorder:
    """Sends every committed write to the event recorder, which gives it a sequence number."""

    def __init__(self, url, deployment):
        self.url = f"{url}/runs/{deployment}/events" if url else None

    def __call__(self, store, key, op, value, event, cause):
        if self.url:
            call("POST", self.url, {"store": store, "key": key, "op": op, "value": value, "event": event,
                                    "cause": list(cause) if cause else None})


class S3Files:
    """The files store. Works with any S3-compatible service."""

    def __init__(self, client, bucket):
        self.c, self.bucket = client, bucket

    def get(self, key):
        try:
            return json.loads(self.c.get_object(Bucket=self.bucket, Key=f"{key}.json")["Body"].read())
        except self.c.exceptions.NoSuchKey:
            return None

    def put(self, key, value):
        self.c.put_object(Bucket=self.bucket, Key=f"{key}.json", Body=json.dumps(value, sort_keys=True).encode(),
                          ContentType="application/json")

    def delete(self, key):
        self.c.delete_object(Bucket=self.bucket, Key=f"{key}.json")

    def list(self, prefix=""):
        return sorted(self.iter_keys(prefix))

    def iter_keys(self, prefix=""):
        for page in self.c.get_paginator("list_objects_v2").paginate(Bucket=self.bucket, Prefix=prefix):
            for o in page.get("Contents", []):
                yield o["Key"].removesuffix(".json")

    def all(self):
        keys = self.list()
        with ThreadPoolExecutor(12) as ex:
            return dict(zip(keys, ex.map(self.get, keys)))


def s3_client(endpoint, access_key, secret_key):
    import boto3
    from botocore.config import Config
    return boto3.client("s3", endpoint_url=endpoint, region_name="us-east-1", aws_access_key_id=access_key,
                        aws_secret_access_key=secret_key,
                        config=Config(s3={"addressing_style": "path"}, max_pool_connections=32,
                                      retries={"max_attempts": 3}))


def env(name, default=None):
    v = os.environ.get(name, default)
    if v is None:
        raise RuntimeError(f"Missing setting {name}")
    return v
