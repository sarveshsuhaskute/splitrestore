import pytest
from fastapi.testclient import TestClient

from splitrestore import api, incident, sla
from splitrestore.explain import Explainer
from splitrestore.fast_engine import FastEngine
from splitrestore.plan import BackupPlan

M = 60_000
c = TestClient(api.app)


def report(hand_log, plan, recovery=None):
    fe = FastEngine(hand_log)
    out = fe.evaluate(plan)
    return incident.build(hand_log, out, Explainer(hand_log, fe.truth).explain_all(out), sla.measure(hand_log, plan, recovery), "test")


def test_sla_measures_the_oldest_backup(hand_log):
    s = sla.measure(hand_log, BackupPlan(14 * M, 4 * M, 15 * M), 12.5)
    assert s["rpo"]["measured_s"] == 11 * 60 and s["rpo"]["store"] == "files"
    assert s["rpo"]["pass"] is False  # the target is 10 minutes
    assert s["rto"]["pass"] is True
    assert sla.measure(hand_log, BackupPlan.aligned(15 * M), 61)["rto"]["pass"] is False
    assert sla.measure(hand_log, BackupPlan.aligned(15 * M))["rto"]["pass"] is None  # never guess a recovery time


def test_incident_report_fails_with_damage_and_names_the_customer(hand_log):
    r = report(hand_log, BackupPlan(13 * M, 15 * M, 14 * M), 5)
    assert r["result"] == "FAIL"
    assert r["affected"][0]["customer"] == "Diya Rao"
    md = incident.to_markdown(r)
    for part in ("Result: FAIL", "## Timeline", "## Impact", "## Cause", "## Recommended action", "Box B-1 is marked safe", "10:13:00"):
        assert part in md


def test_incident_report_passes_only_without_broken_rules(hand_log):
    assert report(hand_log, BackupPlan.aligned(15 * M), 5)["result"] == "PASS"
    # A rebuilt order without its prescription is labelled LOST, but the report must still fail
    late = report(hand_log, BackupPlan(0, 0, 15 * M, repair=True), 5)
    assert late["result"] == "FAIL"
    assert any("upload their prescription again" in a for a in late["actions"])


def test_report_never_invents_a_recovery_time(hand_log):
    assert "not measured" in incident.to_markdown(report(hand_log, BackupPlan.aligned(15 * M)))


BODY = {"seed": 3, "profile": "small", "plan": {"orders": 500_000, "files": 400_000, "sensors": 450_000}}


def test_evaluate_matches_the_engine():
    r = c.post("/api/evaluate", json=BODY).json()
    fe = api.engine(3, "small")
    d = fe.evaluate(BackupPlan(500_000, 400_000, 450_000)).damage
    assert r["total"] == d.total and r["counts"] == d.counts and r["sla"]["rto"]["measured_s"] is None
    assert len(r["problems"]) == len(d.broken_rules)


def test_run_log_and_incident_export():
    r = c.get("/api/runs/small/3").json()
    assert r["no_disaster_problems"] == 0 and len(r["events"]) > 50
    x = c.post("/api/incident?format=md", json=BODY)
    assert x.text.startswith("# Incident report") and "attachment" in x.headers["content-disposition"]


def test_risk_model_endpoint_returns_the_truth_next_to_the_estimate():
    r = c.post("/api/model/predict", json=BODY).json()
    assert r["actual_total"] == c.post("/api/evaluate", json=BODY).json()["total"]
    assert r["predicted_total"] >= 0
    assert c.post("/api/model/predict", json={**BODY, "plan": {**BODY["plan"], "repair": True}}).status_code == 422


def test_search_job_finishes():
    import time
    i = c.post("/api/search", json={"seed": 3, "profile": "small", "budget": 30}).json()["id"]
    for _ in range(200):
        j = c.get(f"/api/search/{i}").json()
        if j["status"] != "running":
            break
        time.sleep(0.05)
    assert j["status"] == "done", j["error"]
    assert max(m["score"] for m in j["methods"].values()) == j["methods"]["exhaustive"]["score"]


@pytest.mark.parametrize("path,body", [("/api/evaluate", {**BODY, "profile": "nonsense"}), ("/api/evaluate", {**BODY, "seed": -1}),
                                       ("/api/search", {"seed": 1, "profile": "small", "objective": "x"}),
                                       ("/api/search", {"seed": 1, "profile": "small", "budget": 10**9})])
def test_bad_input_is_rejected(path, body):
    assert c.post(path, json=body).status_code == 422


def test_unknown_things_are_404():
    assert c.get("/api/search/nope").status_code == 404
    assert c.get("/api/demo/mars").status_code == 404


def test_demo_steps_cannot_be_skipped(monkeypatch):
    monkeypatch.setattr(api, "dep", lambda name: object())
    api.demos.pop("private", None)
    for step in ("backup", "wipe", "restore", "reveal"):
        assert c.post(f"/api/demo/private/{step}", json={}).status_code == 409
    assert c.get("/api/incident/demo/private").status_code == 404
