"""Turns a restored, idle state into damage: TORN, LOST, EXTERNAL and UNFINISHED problems with a score."""
from collections import Counter
from dataclasses import dataclass, field

from .config import rules_file
from .rules import VIRTUAL, Violation, check, facts, matches, store_of

BY_MESSAGE = ("invoice", "alert", "box", "order")  # written while handling a queue message (box: its unsafe mark)
CATEGORIES = ("torn", "lost", "external", "unfinished")


@dataclass(frozen=True)
class Finding:
    category: str
    rule: str  # rule id, or "lost_<entity>"
    severity: int
    violation: Violation | None
    lost_entity: str = ""
    lost_id: str = ""

    @property
    def ident(self):
        v = self.violation
        return (self.category, self.rule, v.subject_key if v else self.lost_id)


@dataclass
class Damage:
    findings: list[Finding]
    lost_records: int  # every missing record, including those already explained by another problem
    counts: dict = field(init=False)
    scores: dict = field(init=False)

    def __post_init__(self):
        c, s = Counter(), Counter()
        for f in self.findings:
            c[f.category] += 1
            s[f.category] += f.severity
        self.counts = {k: c[k] for k in CATEGORIES}
        self.scores = {k: s[k] for k in CATEGORIES}

    @property
    def total(self):
        return sum(self.scores.values())

    @property
    def count(self):
        return len(self.findings)

    @property
    def broken_rules(self):
        """Findings where a rule is broken, whatever the cause. Only records that vanished without a trace are left out."""
        return [f for f in self.findings if f.violation]

    @property
    def broken_score(self):
        return sum(f.severity for f in self.broken_rules)

    def by_rule(self):
        return dict(sorted(Counter(f.rule for f in self.findings).items()))

    def idents(self):
        return sorted(f.ident for f in self.findings)


class Truth:
    """What was true just before the disaster, and when each fact first became true."""

    def __init__(self, log):
        self.log = log
        n = len(log)
        self.state = {s: log.state_at(s, n) for s in ("orders", "files", "sensors", "queue", "ledger")}
        self.facts = facts(self.state)
        self.first = {}  # (entity, id) -> seq of the write that first made the fact true
        for e in log.events:
            if e.op != "put" or e.store in ("queue", "ledger"):
                continue
            for (ent, ident) in facts({e.store: {e.key: e.value}}):
                self.first.setdefault((ent, ident), e.seq)
            if e.key.startswith("box/"):
                self.first.setdefault(("box", e.value["box_id"]), e.seq)
            if e.key.startswith("order/") and e.value["status"] == "COMPLETED":
                self.first.setdefault(("order_completed", e.value["order_id"]), e.seq)


def missing_seq(truth, state, rule, v):
    """The write whose absence caused this violation, or None if there is no single such write."""
    ent, ident = v.missing_entity, v.missing_id
    if not ent:
        return None
    if rule["id"] == "alerted_box_is_unsafe":
        ent = "unsafe_box" if v.found else "box"
    elif rule["id"] == "paid_order_is_finished":
        ent = "order_completed"
    return truth.first.get((ent, ident))


def assess(state, truth, cuts, cfg=None) -> Damage:
    """`state` must already be idle. `cuts` are the backup positions, used to tell a gap from a lost message."""
    cfg = cfg or rules_file()
    by_id = {r["id"]: r for r in cfg["rules"]}
    findings, covered = [], set()
    for v in check(state, cfg["rules"]):
        r = by_id[v.rule]
        cat = r["category"]
        subj = state[store_of(v.subject_entity)][v.subject_key]
        if cat == "torn":
            seq = missing_seq(truth, state, r, v)
            sub_store = store_of(v.subject_entity)
            miss_store = store_of(v.missing_entity) if v.missing_entity else None
            if seq and seq > cuts.get(sub_store, 0) and seq > cuts.get(miss_store, 0):
                cat = "unfinished" if v.missing_entity in BY_MESSAGE else "lost"
        findings.append(Finding(cat, v.rule, r["severity"], v))
        if v.missing_entity:
            covered.add((v.missing_entity, v.missing_id))
        for c in r.get("covers", []):
            covered.add((c["entity"], subj[c["key"][1:]]))
    have = facts(state, cfg["lost"])
    gone = [f for f in truth.facts if f not in have]
    sev = {x["entity"]: x["severity"] for x in cfg["lost"]}
    for ent, ident in gone:
        if (ent, ident) not in covered:
            findings.append(Finding("lost", f"lost_{ent}", sev[ent], None, ent, ident))
    return Damage(findings, len(gone))
