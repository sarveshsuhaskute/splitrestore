"""Deterministic traffic: customers, orders and delivery-box sensors, driven by a virtual clock.

`make_requests` decides what customers and sensors do. `simulate` plays those requests, and the queue
messages they cause, through the real MedRoute handlers in memory and records the event log. The LIVE
mode sends the same requests to the running deployments instead.
"""
import heapq
import random
from dataclasses import dataclass

from medroute import handlers
from medroute.context import Ctx, MemoryBackend

from .config import settings
from .eventlog import EventLog

FIRST = ["Aarav", "Diya", "Ishaan", "Meera", "Kabir", "Ananya", "Rohan", "Sara", "Vikram", "Nisha",
         "Arjun", "Priya", "Dev", "Leela", "Farhan", "Tara", "Neel", "Zoya", "Om", "Kavya"]
LAST = ["Rao", "Iyer", "Khan", "Patel", "Das", "Menon", "Gupta", "Nair", "Bose", "Joshi", "Reddy", "Shah"]
MEDICINES = ["Insulin glargine", "Hepatitis B vaccine", "Adalimumab", "Latanoprost drops", "Amoxicillin suspension"]


@dataclass(frozen=True)
class Request:
    at: int  # virtual ms
    kind: str
    body: dict


def _profile(profile):
    return settings()["traffic"][profile] if isinstance(profile, str) else profile


def make_requests(seed, profile="normal") -> list[Request]:
    p = _profile(profile)
    rng = random.Random(f"splitrestore:{seed}")
    out, t, n = [], 0.0, 0
    end = p["minutes"] * 60_000
    while True:
        t += rng.expovariate(p["orders_per_minute"] / 60_000)
        if t >= end:
            break
        n += 1
        oid, box = f"O-{n:03d}", f"B-{n:03d}"
        r = {"order_id": oid, "box_id": box, "customer_name": f"{rng.choice(FIRST)} {rng.choice(LAST)}",
             "medicine": rng.choice(MEDICINES), "amount": rng.randrange(15_000, 250_000, 50)}
        pay_at = t + rng.uniform(15_000, 90_000)
        out.append(Request(int(t), "upload_prescription", r))
        out.append(Request(int(pay_at), "checkout", r))
        hot = rng.random() < p["hot_box_share"]
        hot_from = rng.randrange(1, p["readings_per_box"]) if hot else None
        hot_len = rng.randint(1, 3)
        rt = pay_at + rng.uniform(5_000, 40_000)
        for i in range(1, p["readings_per_box"] + 1):
            is_hot = hot and hot_from < i <= hot_from + hot_len
            temp = rng.randint(85, 140) if is_hot else rng.randint(25, 72)
            out.append(Request(int(rt), "sensor_reading", {"box_id": box, "n": i, "temp_dc": temp}))
            rt += p["reading_every_s"] * 1000 * rng.uniform(0.7, 1.3)
    out = [r for r in out if r.at < end]  # traffic stops here; the app then finishes its queue and the disaster hits
    return sorted(out, key=lambda r: (r.at, r.kind, r.body.get("order_id") or r.body["box_id"], r.body.get("n", 0)))


def simulate(seed, profile="normal", options=()) -> EventLog:
    """Run the traffic until every message is finished. The same seed always gives the same log.

    `options` switches on protections of the app (see medroute.context). All other writes keep their times, so runs
    with and without a protection can be compared one to one. Only the queue's "message finished" records can move by 0.2 s.
    """
    p = _profile(profile)
    rng = random.Random(f"delays:{seed}")
    log = EventLog({"seed": seed, "profile": profile if isinstance(profile, str) else "custom",
                    "traffic_end": p["minutes"] * 60_000, **({"options": sorted(options)} if options else {})})
    backend, heap, order = MemoryBackend(), [], 0
    now = 0

    def push(at, item):
        nonlocal order
        order += 1
        heapq.heappush(heap, (int(at), order, item))

    def record(events):
        for i, w in enumerate(events):
            e = log.append(now, **w, together=i > 0)
            if e.store == "queue" and e.op == "put":
                wait = rng.uniform(30_000, 90_000) if rng.random() < 0.1 else rng.uniform(1_500, 20_000)
                push(e.vtime + wait, ("message", e.key, e.value))

    ctx = Ctx(backend, record, options)
    for r in make_requests(seed, p):
        push(r.at, ("request", r))
    while heap:
        at, _, item = heapq.heappop(heap)
        now = max(now, at)
        if item[0] == "request":
            gen, key = handlers.REQUESTS[item[1].kind](ctx, item[1].body), None
        elif item[0] == "message":
            gen, key = handlers.on_message(ctx, item[2]), item[1]
        else:
            gen, key = item[1], item[2]
        try:
            step = next(gen)
            push(now + (200 if step == handlers.QUICK else rng.uniform(100, 1_500)), ("step", gen, key))
        except StopIteration:
            if key:
                backend.delete("queue", key)
                ctx.ack(key)
    return log
