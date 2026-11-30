import json
from datetime import date, timedelta
from pathlib import Path

import pytest

from invoice_gen.catalog import load_catalog
from invoice_gen.cohorts import Cohort, load_outpatient_modules
from invoice_gen.pipeline import run_batch
from invoice_gen.rule_based import rule_based_plan
from invoice_gen.scenarios import load_scenarios

ROOT = Path(__file__).resolve().parents[1]
CATALOG = load_catalog(ROOT / "data" / "service_catalog.json")
LIBRARY = load_scenarios(ROOT / "data" / "demo_scenarios.json")
CONFIG = load_outpatient_modules()
START = date(2026, 11, 30)


def generate(tmp_path: Path, cohort: Cohort, **options) -> dict:
    parameters = {
        "mode": "rule-based",
        "scenario_id": cohort.assignment[0],
        "user_request": "Synthetic outpatient cohort",
        "count": len(cohort.assignment),
        "period_start": START,
        "period_end": START,
        "age_min": 45,
        "age_max": 85,
        "seed": 42,
        "catalog": CATALOG,
        "library": LIBRARY,
        "output_root": tmp_path,
        "export_formats": ("json",),
        "cohort": cohort,
    }
    return run_batch(**(parameters | options))


def read_dataset(report: dict) -> dict:
    return json.loads((Path(report["run_dir"]) / "cohort.json").read_text(encoding="utf-8"))


def test_mixed_cohort_links_and_replay(tmp_path: Path):
    cohort = Cohort(CONFIG, {"heart_failure_only": 2, "kidney_disease_only": 1, "heart_and_kidney": 2}, 30)
    report = generate(tmp_path, cohort)
    assert report["cohort"]["by_icd10gm_code"] == {"I50.9": 4, "N18.9": 3}
    assert report["cohort"]["billed_encounters"] == 5
    assert report["quality"]["validation_checks"]["official_source"]["passed"] == 5
    assert report["quality"]["validation_checks"]["cohort_links"]["passed"] == 5

    dataset = read_dataset(report)
    assert dataset["synthetic"] and len(dataset["patients"]) == 5
    assert len(dataset["conditions"]) == 7 and len(dataset["encounters"]) == 10
    patients = {patient["id"]: patient for patient in dataset["patients"]}
    conditions = {condition["id"]: condition for condition in dataset["conditions"]}
    invoices = {
        row["invoice_number"]: json.loads(Path(row["json"]).read_text(encoding="utf-8"))
        for row in report["invoices"]
    }
    for encounter in dataset["encounters"]:
        patient_id = encounter["patient_id"]
        assert patient_id in patients
        assert all(conditions[key]["patient_id"] == patient_id for key in encounter["condition_ids"])
        if patients[patient_id]["group"] == "heart_and_kidney":
            assert {conditions[key]["code"] for key in encounter["condition_ids"]} == {"I50.9", "N18.9"}
        if encounter["kind"] == "billed_outpatient_consultation":
            assert encounter["date"] == START.isoformat()
            invoice = invoices[encounter["invoice_number"]]
            assert invoice["patient_number"] == patient_id
            assert encounter["service_codes"] == ["1"]
            assert invoice["totals"]["gross_eur"] == "10.72"
        else:
            assert encounter["date"] == (START + timedelta(days=30)).isoformat()
            assert "invoice_number" not in encounter
    replay = generate(tmp_path, cohort, export_formats=("pdf",))
    assert read_dataset(replay) == dataset
    assert all(set(row["files"]) == {"pdf"} for row in replay["invoices"])


def test_cohort_limit_and_optional_follow_up(tmp_path: Path):
    cohort = Cohort(CONFIG, {"heart_and_kidney": 50}, None)
    report = generate(tmp_path, cohort)
    assert report["cohort"]["patients"] == 50
    assert report["cohort"]["conditions"] == 100
    assert report["cohort"]["encounters"] == 50
    with pytest.raises(ValueError, match="1 to 50"):
        Cohort(CONFIG, {"heart_failure_only": 51}, None)


def test_llm_can_plan_combined_cohort_without_changing_source_labels(tmp_path: Path):
    from random import Random

    cohort = Cohort(CONFIG, {"heart_and_kidney": 1}, 14)
    scenario = cohort.invoice_library(LIBRARY).by_id("heart_and_kidney")

    class Model:
        def complete(self, messages):
            prompt = json.loads(messages[1]["content"])
            assert prompt["required_codes"] == ["1"]
            assert prompt["diagnosis_id"] == "heart_and_kidney"
            plan = rule_based_plan(scenario, Random(1), variation=1)
            return plan.model_copy(update={"case_summary": "This wording came from a mock."}).model_dump(mode="json")

    report = generate(tmp_path, cohort, mode="llm", seed=None, client=Model())
    assert report["checks"]["passed_on_first_attempt"] == 1
    assert "came from a mock" not in report["invoices"][0]["case_summary"]
    assert report["cohort"]["by_icd10gm_code"] == {"I50.9": 1, "N18.9": 1}


def test_default_draw_replays_and_reaches_every_specialty(tmp_path: Path):
    options = {
        "mode": "rule-based",
        "scenario_id": LIBRARY.ids()[0],
        "user_request": "Synthetic outpatient cases",
        "count": len(LIBRARY.ids()) + len(CONFIG["groups"]),
        "period_start": START,
        "period_end": START + timedelta(days=60),
        "age_min": 45,
        "age_max": 85,
        "catalog": CATALOG,
        "library": LIBRARY,
        "output_root": tmp_path,
        "export_formats": ("json",),
        "random_scenarios": True,
    }
    first = run_batch(**options, seed=42)
    replay = run_batch(**options, seed=42)
    different = run_batch(**options, seed=43)
    assert first["scenario_ids"] == replay["scenario_ids"]
    assert first["scenario_ids"] != different["scenario_ids"]
    assert len(set(first["scenario_ids"][:7])) == 7
    assert set(first["scenario_ids"]) == {*LIBRARY.ids(), *CONFIG["groups"]}
    assert first["parameters"]["scenario_selection"] == "random"
    assert [item["files"] for item in first["invoices"]] == [item["files"] for item in replay["invoices"]]
    cohort = read_dataset(first)
    assert cohort == read_dataset(replay)
    cohort_cases = [item for item in first["invoices"] if item["scenario_id"] in CONFIG["groups"]]
    assert first["cohort"]["patients"] == len(cohort_cases)
    assert first["quality"]["validation_checks"]["cohort_links"]["passed"] == len(cohort_cases)
    assert first["quality"]["validation_checks"]["official_source"]["passed"] == options["count"]


def test_default_draw_short_period_only_uses_eligible_cases(tmp_path: Path):
    eligible = {s.id for s in LIBRARY.scenarios if s.min_period_days == 0} | CONFIG["groups"].keys()
    result = run_batch(
        mode="rule-based", scenario_id=LIBRARY.ids()[0], user_request="Synthetic outpatient cases",
        count=len(eligible), period_start=START, period_end=START, age_min=45, age_max=85, seed=None,
        catalog=CATALOG, library=LIBRARY, output_root=tmp_path, export_formats=("json",),
        random_scenarios=True,
    )
    assert isinstance(result["seed"], int)
    assert set(result["scenario_ids"]) == eligible
    assert result["cohort"]["patients"] == 3
