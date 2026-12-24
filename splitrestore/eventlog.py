"""Event log: every committed write, in order, with the write that caused it."""
import hashlib
import json
from bisect import bisect_right
from dataclasses import asdict, dataclass

FOLLOW_UPS = {"sensors": ("box marked unsafe",)}
DAY_START_MS = 10 * 3600 * 1000  # virtual time zero is shown as 10:00:00


def clock(ms: int) -> str:
    s = (DAY_START_MS + int(ms)) // 1000
    return f"{s // 3600 % 24:02d}:{s // 60 % 60:02d}:{s % 60:02d}"


@dataclass(frozen=True, slots=True)
class Event:
    seq: int
    vtime: int  # virtual milliseconds since the run started
    store: str
    key: str
    op: str  # "put" or "delete"
    value: dict | None
    event: str  # plain-English name of what happened
    cause: int | None  # seq of the write that led to this one


class EventLog:
    def __init__(self, meta=None):
        self.events: list[Event] = []
        self.meta = meta or {}
        self._last_for = {}  # (store, key) -> last seq
        self._times = []
        self._own = {}  # store -> list of seqs
        self._state_cache = {}
        self._facts = None

    def __len__(self):
        return len(self.events)

    def append(self, vtime, store, key, op, value, event, cause=None, together=False):
        """`cause` is a (store, key) pair, resolved to that key's latest write. Times are made strictly increasing,
        except for writes committed `together` with the previous one: no backup time can separate those."""
        vtime = self._times[-1] if together else int(vtime)
        if self._times and vtime <= self._times[-1] and not together:
            vtime = self._times[-1] + 1
        cause_seq = self._last_for.get(tuple(cause)) if cause else None
        e = Event(len(self.events) + 1, vtime, store, key, op, value, event, cause_seq)
        self.events.append(e)
        self._times.append(vtime)
        self._own.setdefault(store, []).append(e.seq)
        self._last_for[(store, key)] = e.seq
        self._state_cache.clear()
        self._facts = None
        return e

    @property
    def end(self) -> int:
        return self._times[-1] if self._times else 0

    def at(self, seq) -> Event:
        return self.events[seq - 1]

    def cut(self, vtime) -> int:
        """Sequence number of the last write at or before this time (0 = before everything)."""
        return bisect_right(self._times, vtime)

    def own_index(self, store, seq) -> int:
        return bisect_right(self._own.get(store, []), seq)

    def boundaries(self, store, lo, hi) -> list[int]:
        """Backup times worth testing for one store.

        What a backup contains only changes when that store is written, so the start of the range plus the store's
        own write times cover every distinct content. One more moment matters for the sensors store: once the box
        has been marked unsafe in the orders store, an old orders backup is to blame for a missing mark, and before
        that moment a lost queue message is. The label changes there although the content does not.
        """
        extra = FOLLOW_UPS.get(store, ())
        times = sorted({e.vtime for e in self.events if e.store == store or e.event in extra})
        return [lo] + [t for t in times if lo < t <= hi]

    def state_at(self, store, seq) -> dict:
        """Contents of one store after the write `seq`. The result is shared: copy before changing it."""
        n = self.own_index(store, seq)
        hit = self._state_cache.get((store, n))
        if hit is not None:
            return hit
        start, state = 0, {}
        for m in range(n - 1, max(n - 200, -1), -1):  # continue from the nearest cached earlier state
            if (store, m) in self._state_cache:
                start, state = m, dict(self._state_cache[(store, m)])
                break
        for s in self._own.get(store, [])[start:n]:
            e = self.at(s)
            if e.op == "put":
                state[e.key] = e.value
            else:
                state.pop(e.key, None)
        self._state_cache[(store, n)] = state
        return state

    def chain(self, seq) -> list[Event]:
        """The event and everything that led to it, oldest first."""
        out = []
        while seq:
            e = self.at(seq)
            out.append(e)
            seq = e.cause
        return out[::-1]

    # ---- saving ----
    def to_jsonl(self) -> str:
        head = json.dumps({"meta": self.meta}, sort_keys=True)
        return "\n".join([head] + [json.dumps(asdict(e), sort_keys=True) for e in self.events]) + "\n"

    @classmethod
    def from_jsonl(cls, text):
        lines = text.strip().split("\n")
        log = cls(json.loads(lines[0])["meta"])
        for line in lines[1:]:
            d = json.loads(line)
            cause = (log.at(d["cause"]).store, log.at(d["cause"]).key) if d["cause"] else None
            e = log.append(d["vtime"], d["store"], d["key"], d["op"], d["value"], d["event"], cause,
                           together=d["vtime"] == log.end and len(log) > 0)
            if e.cause != d["cause"] or e.seq != d["seq"]:
                # A later write to the same key hides the original cause; keep what was recorded.
                log.events[-1] = Event(**d)
        return log

    def digest(self) -> str:
        return hashlib.sha256(self.to_jsonl().encode()).hexdigest()
