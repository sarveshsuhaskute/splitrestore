from splitrestore.eventlog import EventLog, clock
from splitrestore.traffic import make_requests, simulate

MIN = 60_000


def test_same_seed_same_log_and_different_seed_differs():
    assert simulate(5).digest() == simulate(5).digest()
    assert simulate(5).digest() != simulate(6).digest()
    assert make_requests(5) == make_requests(5)


def test_times_and_sequence_numbers_strictly_increase():
    ev = simulate(3).events
    assert [e.seq for e in ev] == list(range(1, len(ev) + 1))
    assert all(a.vtime < b.vtime for a, b in zip(ev, ev[1:]))


def test_every_cause_comes_earlier():
    for e in simulate(3).events:
        assert e.cause is None or e.cause < e.seq


def test_state_at_replays_puts_and_deletes(hand_log):
    assert hand_log.state_at("queue", 5) == {"msg/process-O-1": {"type": "process_order", "order_id": "O-1"}}
    assert hand_log.state_at("queue", 9) == {}
    assert hand_log.state_at("orders", 7)["order/O-1"]["status"] == "PAID"
    assert hand_log.state_at("orders", 8)["order/O-1"]["status"] == "COMPLETED"
    assert hand_log.state_at("orders", 2) == {}


def test_state_cache_does_not_change_results():
    a, b = simulate(9), simulate(9)
    for seq in range(0, len(a), 37):
        for store in ("orders", "files", "sensors", "queue", "ledger"):
            fresh = {}
            for e in b.events[:seq]:
                if e.store == store:
                    fresh[e.key] = e.value
                    if e.op == "delete":
                        del fresh[e.key]
            assert a.state_at(store, seq) == fresh


def test_cut_and_boundaries(hand_log):
    assert hand_log.cut(0) == 0
    assert hand_log.cut(3 * MIN) == 3
    assert hand_log.cut(3 * MIN + 1) == 3
    assert hand_log.boundaries("files", 2 * MIN, 10 * MIN) == [2 * MIN, 7 * MIN]
    assert hand_log.boundaries("sensors", 0, 15 * MIN) == [0, 10 * MIN, 11 * MIN, 13 * MIN, 14 * MIN]


def test_chain_is_the_full_story(hand_log):
    assert [e.seq for e in hand_log.chain(14)] == [1, 2, 3, 4, 11, 13, 14]


def test_save_and_load():
    log = simulate(2, "small")
    assert EventLog.from_jsonl(log.to_jsonl()).digest() == log.digest()


def test_clock():
    assert clock(0) == "10:00:00"
    assert clock(42 * MIN + 5000) == "10:42:05"
