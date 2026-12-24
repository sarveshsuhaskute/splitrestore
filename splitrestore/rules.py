"""Evaluates the rules in config/rules.yaml against a snapshot {store: {key: value}}."""
from collections import defaultdict
from dataclasses import dataclass, field

from medroute.keys import PREFIXES, STORE_OF

from .config import rules_file

VIRTUAL = {"unsafe_box": ("box", {"status": "UNSAFE"})}  # a box counts as "unsafe_box" once it is marked


@dataclass(frozen=True)
class Violation:
    rule: str
    subject_entity: str
    subject_key: str  # full store key of the first record
    missing_entity: str  # what should have existed ("" for at_most rules)
    missing_id: str  # its business id
    found: tuple = field(default=(), compare=False)  # keys of related records that do exist


def matches(value, when):
    for f, want in (when or {}).items():
        have = value.get(f)
        if isinstance(want, dict):
            if "gt" in want and not (have is not None and have > want["gt"]):
                return False
        elif have != want:
            return False
    return True


def split_entities(state) -> dict:
    ents = defaultdict(list)
    for store in ("orders", "files", "sensors", "ledger", "queue"):
        for key, v in state.get(store, {}).items():
            ents[PREFIXES[key[: key.index("/") + 1]]].append((key, v))
    return ents


def _resolve(v, subject):
    return subject.get(v[1:]) if isinstance(v, str) and v.startswith("$") else v


def check(state, rules=None) -> list[Violation]:
    rules = rules or rules_file()["rules"]
    ents = split_entities(state)
    indexes = {}

    def lookup(entity, fields, values):
        idx = indexes.get((entity, fields))
        if idx is None:
            idx = indexes[(entity, fields)] = defaultdict(list)
            for key, v in ents[entity]:
                idx[tuple(v.get(f) for f in fields)].append((key, v))
        return idx.get(values, ())

    out = []
    for r in rules:
        seen = set()
        for key, subj in ents[r["for_each"]]:
            if not matches(subj, r.get("when")):
                continue
            if "once_per" in r:
                if subj[r["once_per"]] in seen:
                    continue
            need = r.get("must_have") or r["at_most"]
            fields = tuple(need["where"])
            values = tuple(_resolve(v, subj) for v in need["where"].values())
            found = lookup(need["entity"], fields, values)
            if "at_most" in r:
                bad = len(found) > need["count"]
                missing = ("", "")
            else:
                extra = {f: _resolve(v, subj) for f, v in need.get("with", {}).items()}
                bad = not any(matches(v, extra) for _, v in found)
                missing = (need["entity"], str(values[0]))
            if bad:
                if "once_per" in r:
                    seen.add(subj[r["once_per"]])
                out.append(Violation(r["id"], r["for_each"], key, *missing, tuple(sorted(k for k, _ in found))))
    return out


def facts(state, lost_rules=None) -> dict:
    """The records whose disappearance counts as LOST: {(entity, id): store key}."""
    lost_rules = lost_rules or rules_file()["lost"]
    ents = split_entities({k: v for k, v in state.items() if k != "ledger"})
    out = {}
    for lr in lost_rules:
        real, when = VIRTUAL.get(lr["entity"], (lr["entity"], None))
        for key, v in ents[real]:
            if matches(v, when):
                out[(lr["entity"], v[lr["key"]])] = key
    return out


def store_of(entity):
    return STORE_OF[VIRTUAL.get(entity, (entity,))[0]]
