"""The numbers quoted in the documents must match results/summary.json, and every link must lead somewhere."""
import json
import re

import pytest

from splitrestore.config import ROOT

R = json.loads((ROOT / "results" / "summary.json").read_text())
REPORT, VIVA, SLIDES = ((ROOT / "docs" / f"{n}.md").read_text() for n in ("REPORT", "VIVA", "SLIDES"))
ROWS = {r["name"]: r for r in R["e3"]["rows"]}
GAP = {g["gap_s"]: g for g in R["e1"]["by_gap"]}
ORDER = lambda o: next(p for p in R["e1"]["torn_by_order"][o] if p["gap_s"] == 300)["median"]
TESTS = lambda runs, m: R["e2"][runs]["methods"][m]["tests_needed"]["0.95"]["median_tests_all_runs"]
NUM = lambda v: f"{v:g}"
REPAIR_ONLY = next(c for c in R["e3"]["pause_curve"] if c["repair"] and c["pause_s"] == 0)["broken"]["mean"]
END = lambda m: 100 * R["e2"]["normal_torn"]["methods"][m]["final_share"]["mean"]


@pytest.mark.parametrize("doc,text", [
    (REPORT, f"median score of {GAP[300]['torn']['median']:.1f} with a five-minute gap"),
    (REPORT, f"60 seconds give a median score of {GAP[60]['torn']['median']:.1f} and 300 seconds give {GAP[300]['torn']['median']:.1f}"),
    (REPORT, f"a median of {NUM(TESTS('small_torn', 'ai'))} tests, against {NUM(TESTS('small_torn', 'guided'))}"),
    (REPORT, f"On normal runs it was {NUM(TESTS('normal_torn', 'ai'))} against {NUM(TESTS('normal_torn', 'guided'))}"),
    (REPORT, f"guided search ended at {END('guided'):.1f} percent and AI-guided search at {END('ai'):.1f} percent"),
    (REPORT, f"falls from {ROWS['Alphabetical order']['broken']['mean']:.1f} for the best simple baseline to {ROWS['Recommended']['broken']['mean']:.1f}"),
    (REPORT, f"the alphabetical order with repair scores {REPAIR_ONLY:.1f}"),
    (REPORT, "torn damage falls from {:.1f} to {:.1f}, but the total score rises from {:.1f} to {:.1f}".format(
        *(ROWS[n][k]["median"] for k in ("torn", "total") for n in ("Alphabetical order", "All at the same instant (ideal)")))),
    (REPORT, f"({ROWS['All at the same instant (ideal)']['broken']['median']:.1f} against {ROWS['Alphabetical order']['broken']['median']:.1f})"),
    (REPORT, f"median {ROWS['Recommended']['no_prescription_count']['median']:.1f} per run, up to {ROWS['Recommended']['no_prescription_count']['max']:.0f}"),
    (REPORT, f"rank correlation {R['model']['median_rank_correlation_within_run_torn']:.2f}"),
    (REPORT, f"reduces the mean by {100 * next(r for r in R['e6'] if r['weights'] == 'all equal')['recommended_reduction']:.0f} percent"),
    (REPORT, f"money first by {100 * next(r for r in R['e6'] if r['weights'] == 'money first')['recommended_reduction']:.0f} percent"),
    (VIVA, f"needed {NUM(TESTS('small_torn', 'ai'))} tests (median)"),
    (VIVA, f"Guided search needed {NUM(TESTS('small_torn', 'guided'))}"),
    (VIVA, f"has an R² of {R['model']['r2_torn']:.3f}, and the ranking inside one run is weaker ({R['model']['median_rank_correlation_within_run_torn']:.2f})"),
    (VIVA, f"An R² of {R['model']['r2_total']:.3f}"),
    (VIVA, f"from {ROWS['Alphabetical order']['broken']['mean']:.1f} for the best simple baseline to {ROWS['Recommended']['broken']['mean']:.1f}"),
    (SLIDES, f"median torn score {GAP[300]['torn']['median']:.1f}"),
    (SLIDES, f"{ORDER('files>sensors>orders'):.1f} for the worst order, {ORDER('sensors>orders>files'):.1f} for the best"),
    (SLIDES, f"AI-guided {NUM(TESTS('small_torn', 'ai'))}, guided {NUM(TESTS('small_torn', 'guided'))}"),
])
def test_quoted_numbers_match_the_results(doc, text):
    assert text in doc


def test_all_engine_runs_agree_as_reported():
    e4 = R["e4"]
    assert sum(d["agree"] for d in e4.values()) == sum(d["runs"] for d in e4.values()) == 120
    assert "all 120 plans" in SLIDES and "All 120 plans agreed" in VIVA and "No disagreement was found" in REPORT


@pytest.mark.parametrize("doc", sorted(p.relative_to(ROOT).as_posix() for p in [ROOT / "README.md", *(ROOT / "docs").glob("*.md"), *(ROOT / "extras").rglob("*.md")]))
def test_links_lead_somewhere(doc):
    f = ROOT / doc
    for link in re.findall(r"\]\((?!https?:)([^)#]+)", f.read_text()):
        assert (f.parent / link).exists(), link


def test_there_are_thirty_viva_questions_and_ten_slides():
    assert len(re.findall(r"^\*\*\d+\. ", VIVA, re.M)) == 30
    assert len(re.findall(r"^## \d+\. ", SLIDES, re.M)) == 10


def test_code_guide_names_only_things_that_exist():
    guide = (ROOT / "docs" / "CODE_GUIDE.md").read_text()
    code = "\n".join(p.read_text() for d in ("medroute", "splitrestore") for p in (ROOT / d).rglob("*.py"))
    skip = {"yield"}
    for name in set(re.findall(r"`([A-Za-z_.]+)`", guide)) - skip:
        if "/" in name or name.endswith(".py"):
            continue
        last = name.split(".")[-1]
        assert re.search(rf"\b(def|class) {last}\b|[\"']{last}[\"']", code), name


def test_new_experiments_match_what_the_documents_say():
    e7 = {(r["schedule"], r["fix"]): r for r in R["e7"]["rows"]}
    first = lambda fix: e7["files first", fix]["broken"]["mean"] + 1e-9  # rounds like the tables
    text = f"from {first('No protection'):.1f} to {first('Outbox and idempotency key'):.1f}"
    assert text in REPORT and text in VIVA
    assert f"falls to {first('Repair step'):.1f}, and to {e7['recommended order', 'Repair step']['broken']['mean']:.1f}" in REPORT
    assert all(r["double_charges"]["max"] == 0 for (_, f), r in e7.items() if f in ("Outbox and idempotency key", "All three"))
    assert e7["files first", "Outbox"]["double_charges"]["mean"] > 0.4
    for d in R["e8"].values():
        for r in d["rows"]:
            assert (r["torn"]["min"] > 0) if r["backup"].startswith("naive") else (r["torn"]["max"] == 0)
    off, on = R["e9"]["failover"]
    # The exact numbers of killed pods and double charges change with every run of `make k8s`
    assert off["double_charges"] > 0 == on["double_charges"] and off["completed"] == on["completed"] == off["orders"]
    assert R["e9"]["autoscaling"]["errors"] == 0
