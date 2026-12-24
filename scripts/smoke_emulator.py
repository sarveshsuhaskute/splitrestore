"""Prove that every emulated AWS service this project needs really works.

Run before building on the emulator:  python scripts/smoke_emulator.py
Creates only resources whose names start with "smoke-" and removes them at the end.
"""
import io
import json
import os
import sys
import time
import zipfile

import boto3
from botocore.config import Config

ENDPOINT = os.environ.get("SR_AWS_ENDPOINT", "http://localhost:47566")
if ENDPOINT.split("//")[1].split(":")[0] not in ("localhost", "127.0.0.1"):
    sys.exit("Refusing to run: the endpoint is not local")

KW = dict(endpoint_url=ENDPOINT, region_name="us-east-1", aws_access_key_id="test", aws_secret_access_key="test")
s3 = boto3.client("s3", config=Config(s3={"addressing_style": "path"}), **KW)
ddb, sqs, lam, iam = (boto3.client(n, **KW) for n in ("dynamodb", "sqs", "lambda", "iam"))
results = []


def step(name, fn):
    t = time.perf_counter()
    try:
        detail, ok = fn() or "", True
    except Exception as e:  # report every service, then fail at the end
        detail, ok = f"{type(e).__name__}: {e}", False
    results.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}  {name:<34} {time.perf_counter() - t:6.2f}s  {detail}", flush=True)


def wait(fn, timeout=60):
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.1)
    raise TimeoutError("condition not met")


CODE = '''
import boto3, json, os
def handler(event, context):
    t = boto3.client("dynamodb", endpoint_url=os.environ["ENDPOINT"])
    for r in event.get("Records", []):
        t.put_item(TableName="smoke-table", Item={"pk": {"S": "from-lambda"}, "body": {"S": r["body"]}})
    return {"ok": True, "n": len(event.get("Records", []))}
'''


TRUST = json.dumps({"Version": "2012-10-17", "Statement": [
    {"Effect": "Allow", "Principal": {"Service": "lambda.amazonaws.com"}, "Action": "sts:AssumeRole"}]})


def t_s3():
    s3.create_bucket(Bucket="smoke-bucket")
    s3.put_object(Bucket="smoke-bucket", Key="a/b.json", Body=b"{}")
    s3.copy_object(Bucket="smoke-bucket", Key="c.json", CopySource={"Bucket": "smoke-bucket", "Key": "a/b.json"})
    assert len(s3.list_objects_v2(Bucket="smoke-bucket")["Contents"]) == 2


def t_ddb():
    ddb.create_table(TableName="smoke-table", BillingMode="PAY_PER_REQUEST",
                     AttributeDefinitions=[{"AttributeName": "pk", "AttributeType": "S"}],
                     KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}])
    ddb.put_item(TableName="smoke-table", Item={"pk": {"S": "x"}, "n": {"N": "1"}})
    assert ddb.get_item(TableName="smoke-table", Key={"pk": {"S": "x"}})["Item"]["n"]["N"] == "1"


def t_ddb_backup():
    arn = ddb.create_backup(TableName="smoke-table", BackupName="smoke-bk")["BackupDetails"]["BackupArn"]
    wait(lambda: ddb.describe_backup(BackupArn=arn)["BackupDescription"]["BackupDetails"]["BackupStatus"] == "AVAILABLE")
    ddb.delete_table(TableName="smoke-table")
    ddb.restore_table_from_backup(TargetTableName="smoke-table", BackupArn=arn)
    wait(lambda: ddb.describe_table(TableName="smoke-table")["Table"]["TableStatus"] == "ACTIVE")
    assert ddb.scan(TableName="smoke-table")["Count"] == 1
    ddb.delete_backup(BackupArn=arn)
    return "table deleted and restored from backup under the same name"


def t_sqs():
    q = sqs.create_queue(QueueName="smoke-queue")["QueueUrl"]
    sqs.send_message(QueueUrl=q, MessageBody="hello")
    m = sqs.receive_message(QueueUrl=q, WaitTimeSeconds=2)["Messages"][0]
    sqs.delete_message(QueueUrl=q, ReceiptHandle=m["ReceiptHandle"])


def t_lambda():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("app.py", CODE)
    role = iam.create_role(RoleName="smoke-role", AssumeRolePolicyDocument=TRUST)["Role"]["Arn"]
    lam.create_function(FunctionName="smoke-fn", Runtime="python3.12", Role=role, Handler="app.handler",
                        Architectures=["arm64"], Timeout=30, Code={"ZipFile": buf.getvalue()},
                        Environment={"Variables": {"ENDPOINT": "http://floci:4566"}})
    t = time.perf_counter()
    r = json.load(lam.invoke(FunctionName="smoke-fn", Payload=b"{}")["Payload"])
    cold = time.perf_counter() - t
    assert r.get("ok"), r
    t = time.perf_counter()
    for _ in range(20):
        lam.invoke(FunctionName="smoke-fn", Payload=b"{}")
    return f"cold {cold:.2f}s, warm {(time.perf_counter() - t) / 20 * 1000:.0f} ms"


def t_esm():
    q = sqs.get_queue_url(QueueName="smoke-queue")["QueueUrl"]
    arn = sqs.get_queue_attributes(QueueUrl=q, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
    uid = lam.create_event_source_mapping(EventSourceArn=arn, FunctionName="smoke-fn", BatchSize=5)["UUID"]
    sqs.send_message(QueueUrl=q, MessageBody="via-queue")
    get = lambda: ddb.get_item(TableName="smoke-table", Key={"pk": {"S": "from-lambda"}}).get("Item")
    t = time.perf_counter()
    assert wait(get)["body"]["S"] == "via-queue"
    took = time.perf_counter() - t
    lam.update_event_source_mapping(UUID=uid, Enabled=False)
    wait(lambda: lam.get_event_source_mapping(UUID=uid)["State"] == "Disabled")
    ddb.delete_item(TableName="smoke-table", Key={"pk": {"S": "from-lambda"}})
    sqs.send_message(QueueUrl=q, MessageBody="while-paused")
    time.sleep(3)
    assert get() is None, "a disabled trigger still delivered a message"
    lam.update_event_source_mapping(UUID=uid, Enabled=True)
    assert wait(get)["body"]["S"] == "while-paused"
    lam.delete_event_source_mapping(UUID=uid)
    return f"queue to Lambda to DynamoDB in {took:.2f}s; pause and resume work"


def cleanup():
    lam.delete_function(FunctionName="smoke-fn")
    iam.delete_role(RoleName="smoke-role")
    sqs.delete_queue(QueueUrl=sqs.get_queue_url(QueueName="smoke-queue")["QueueUrl"])
    ddb.delete_table(TableName="smoke-table")
    for o in s3.list_objects_v2(Bucket="smoke-bucket")["Contents"]:
        s3.delete_object(Bucket="smoke-bucket", Key=o["Key"])
    s3.delete_bucket(Bucket="smoke-bucket")


for name, fn in [("S3 put/copy/list", t_s3), ("DynamoDB put/get", t_ddb), ("DynamoDB backup/restore", t_ddb_backup),
                 ("SQS send/receive/delete", t_sqs), ("Lambda create/invoke (arm64)", t_lambda),
                 ("SQS trigger for Lambda", t_esm), ("Clean up", cleanup)]:
    step(name, fn)
sys.exit(0 if all(results) else 1)
