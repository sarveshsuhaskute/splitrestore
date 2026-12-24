"""AWS Lambda entry points."""
import json

from . import handlers
from .aws import lambda_ctx


def api(event, context):
    """Customer and sensor requests: {"kind": ..., "body": ...}"""
    if event.get("kind") == "startup":
        return {"ok": True, "queued_again": handlers.relay(lambda_ctx()) if "outbox" in lambda_ctx().options else 0}
    handlers.run(handlers.REQUESTS[event["kind"]](lambda_ctx(), event["body"]))
    return {"ok": True}


def worker(event, context):
    """SQS trigger. An exception makes SQS deliver the message again."""
    ctx = lambda_ctx()
    results = []
    for r in event["Records"]:
        m = json.loads(r["body"])
        results.append(handlers.run(handlers.on_message(ctx, m["body"])))
        ctx.ack(m["key"])
    return {"results": results}
