from functools import lru_cache

from hypothesis import given, settings
from hypothesis import strategies as st

from splitrestore.explain import Explainer, message_seq
from splitrestore.fast_engine import FastEngine
from splitrestore.plan import BackupPlan
from splitrestore.traffic import simulate

seeds = st.integers(0, 10_000)
profiles = st.sampled_from(["small", "low", "normal"])
frac = st.floats(0, 1)


@lru_cache(64)
def engine(seed, profile):
    return FastEngine(simulate(seed, profile))


@settings(max_examples=40, deadline=None)
@given(seeds, profiles)
def test_same_seed_gives_same_result(seed, profile):
    a, b = simulate(seed, profile), simulate(seed, profile)
    assert a.digest() == b.digest()
    p = BackupPlan(int(a.end * .7), int(a.end * .5), int(a.end * .6))
    assert FastEngine(a).evaluate(p).damage.idents() == FastEngine(b).evaluate(p).damage.idents()


@settings(max_examples=60, deadline=None)
@given(seeds, profiles)
def test_no_disaster_run_has_zero_damage(seed, profile):
    d = engine(seed, profile).no_disaster()
    assert d.count == 0 and d.lost_records == 0


@settings(max_examples=80, deadline=None)
@given(seeds, profiles, frac)
def test_aligned_backups_have_no_torn_damage(seed, profile, x):
    fe = engine(seed, profile)
    t = int(fe.log.end * x)
    assert fe.evaluate(BackupPlan.aligned(t)).damage.counts["torn"] == 0


@settings(max_examples=80, deadline=None)
@given(seeds, profiles, frac)
def test_aligned_backups_with_queue_only_miss_unsent_messages(seed, profile, x):
    """With the queue in the same instant, all queued work finishes. The one exception is the dual-write gap:
    the instant falls after a record was saved but before its queue message was sent."""
    fe = engine(seed, profile)
    t = int(fe.log.end * x)
    out = fe.evaluate(BackupPlan.aligned(t, queue=t))
    assert out.damage.counts["torn"] == 0
    for f in out.damage.findings:
        if f.category == "unfinished":
            sent = message_seq(fe.log, f.violation)
            assert sent > out.cuts["queue"], "a message that was in the backup did not finish its work"


@settings(max_examples=60, deadline=None)
@given(seeds, frac, frac, frac, st.one_of(st.none(), frac), st.booleans())
def test_restore_is_idle_and_every_problem_is_explained(seed, o, f, s, q, rep):
    fe = engine(seed, "small")
    e = fe.log.end
    out = fe.evaluate(BackupPlan(int(e * o), int(e * f), int(e * s), None if q is None else int(e * q), repair=rep))
    assert out.state["queue"] == {}
    assert out.damage.total == sum(x.severity for x in out.damage.findings)
    assert len(set(out.damage.idents())) == out.damage.count
    assert all(x["what"] and x["why"] for x in Explainer(fe.log, fe.truth).explain_all(out))


@settings(max_examples=200, deadline=None)
@given(seeds, frac, frac, frac)
def test_only_event_boundaries_matter(seed, o, f, s):
    """Moving a backup back to the previous boundary never changes what is found or how it is labelled."""
    fe = engine(seed, "small")
    e = fe.log.end
    t = {"orders": int(e * o), "files": int(e * f), "sensors": int(e * s)}
    snapped = {k: max(b for b in fe.log.boundaries(k, 0, e) if b <= v) for k, v in t.items()}
    a = fe.evaluate(BackupPlan(**t)).damage
    b = fe.evaluate(BackupPlan(**snapped)).damage
    assert a.idents() == b.idents()  # same problems with the same category
