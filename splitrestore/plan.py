"""Backup plans: when each store is backed up, with an optional write pause and repair step."""
from dataclasses import dataclass, field, replace

BACKED_UP = ("orders", "files", "sensors")  # the queue is normally not backed up


@dataclass(frozen=True)
class BackupPlan:
    orders: int
    files: int
    sensors: int
    queue: int | None = None  # None: messages in flight are lost
    pause_ms: int = 0  # writes are held back for this long, starting at the first backup
    repair: bool = False  # run the repair step after the restore, before the app restarts
    label: str = field(default="", compare=False)

    @classmethod
    def aligned(cls, t, **kw):
        return cls(t, t, t, **kw)

    @property
    def times(self) -> dict:
        t = {"orders": self.orders, "files": self.files, "sensors": self.sensors}
        if self.queue is not None:
            t["queue"] = self.queue
        return t

    @property
    def start(self):
        return min(self.times.values())

    @property
    def finish(self):
        return max(self.times.values())

    @property
    def gap_ms(self):
        return self.finish - self.start

    def effective(self, t):
        """During a write pause nothing changes, so every backup in it sees the store as it was at the start."""
        return self.start if self.pause_ms and t < self.start + self.pause_ms else t

    def cuts(self, log) -> dict:
        return {s: log.cut(self.effective(t)) for s, t in self.times.items()}

    def with_(self, **kw):
        return replace(self, **kw)

    def to_dict(self):
        return {"orders": self.orders, "files": self.files, "sensors": self.sensors, "queue": self.queue,
                "pause_ms": self.pause_ms, "repair": self.repair, "label": self.label}

    @classmethod
    def from_dict(cls, d):
        return cls(**{k: d[k] for k in ("orders", "files", "sensors", "queue", "pause_ms", "repair", "label") if k in d})
