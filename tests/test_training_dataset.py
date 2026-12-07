import json
import re
from datetime import date
from pathlib import Path
from zipfile import ZipFile

import pytest

from invoice_gen.catalog import load_catalog
from invoice_gen.integrity import verify_invoice_zip
from invoice_gen.models import Invoice
from invoice_gen.scenarios import load_scenarios
from invoice_gen.training import run_training_dataset
from invoice_gen.training_plan import TrainingPlan


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def options(tmp_path):
    return {
        "catalog": load_catalog(ROOT / "data/service_catalog.json"),
        "library": load_scenarios(ROOT / "data/demo_scenarios.json"),
        "output_root": tmp_path / "output",
        "count": 24, "seed": 42,
        "period_start": date(2026, 9, 1),
        "period_end": date(2026, 10, 1),
    }


def test_training_export_and_saved_plan_replay(options):
    report = run_training_dataset(**options)
    folder = Path(report["run_dir"])
    coverage = report["coverage"]
    assert coverage["unique_structures"] == options["count"]
    assert len(coverage["visits"]) == 5
    assert set(coverage["layouts"].values()) == {8}
    assert report["planning_calls"] == 0
    manifest = [json.loads(row) for row in (folder / "manifest.jsonl").read_text(encoding="utf-8").splitlines()]
    assert manifest == report["invoices"]
    with (folder / "invoices.zip").open("rb") as stream:
        results = verify_invoice_zip(stream, report)
    assert len(results) == 48
    assert {row["Status"] for row in results} == {"Matches report"}
    with ZipFile(folder / "invoices.zip") as archive:
        for item in manifest:
            invoice = Invoice.model_validate_json(archive.read(item["files"]["json"]))
            codes = [line.code for line in invoice.line_items if line.code != "1"]
            assert codes == item["primary_codes_by_visit"]
            assert len({line.service_date for line in invoice.line_items}) == len(codes)
            assert len(invoice.line_items) == item["line_count"]
            if item["layout"] == "statement" and item["line_count"] > 4:
                pages = re.findall(rb"/Type /Page\b", archive.read(item["files"]["pdf"]))
                assert len(pages) >= 2
    saved = TrainingPlan.model_validate_json((folder / "plan.json").read_bytes())
    replay = run_training_dataset(**options, plan=saved)
    assert replay["source"] == "saved"
    assert replay["invoices"] == manifest
    assert (Path(replay["run_dir"]) / "invoices.zip").read_bytes() == (folder / "invoices.zip").read_bytes()


def test_ai_plans_alternative_sequences_in_two_calls(options):
    calls = []

    def select(messages, _schema):
        calls.append(json.loads(messages[-1]["content"]))
        return {"pools": [{
            "specialty": "Kardiologie", "consultation": True,
            "visits": [{"codes": ["650", "651"]}, {"codes": ["652", "9999" if len(calls) == 1 else "653"]}],
        }]}

    report = run_training_dataset(**options, request="Two cardiology visits", select=select, model_name="test")
    assert report["source"] == "ai"
    assert report["planning_calls"] == len(calls) == 2
    assert "9999" in calls[-1]["previous_error"]
    assert report["coverage"]["unique_structures"] == 4
    assert report["coverage"]["largest_structure_count"] == 6
    assert report["coverage"]["repeated_structures"] == 20
    assert set(report["coverage"]["billed_codes"]) == {"1", "650", "651", "652", "653"}


def test_invalid_ai_plan_stops_before_creating_output(options):
    with pytest.raises(ValueError, match="rejected after three attempts"):
        run_training_dataset(**options, request="Unsupported services", select=lambda *_: {"pools": []})
    assert not options["output_root"].exists()


def test_named_profiles_full_export_audit_and_replay(options):
    from invoice_gen.batch_review import audit_batch
    from invoice_gen.case_profiles import case_profiles, read_plan
    from invoice_gen.training import training_offerings

    cat, lib = options["catalog"], options["library"]
    profiles = case_profiles(cat, lib, training_offerings(cat, lib))
    settings = dict(options, count=len(profiles), document_layouts=["statement"])
    report = run_training_dataset(**settings, case_ids=list(profiles))
    folder = Path(report["run_dir"])
    assert report["quality"]["errors"] == []
    assert report["quality"]["checked"] == len(profiles)
    assert set(report["coverage"]["cases"]) == set(profiles)
    assert len(report["coverage"]["combinations"]) == len(profiles)
    assert sum(not p.get("surgery") for p in profiles.values()) >= 8
    for row in report["invoices"]:
        p = profiles[row["scenario"]]
        invoice = Invoice.model_validate_json((folder/"pairs"/row["files"]["json"]).read_bytes())
        assert row["layout"] == "statement" and invoice.scenario_id == row["scenario"]
        if p.get("surgery"):
            assert invoice.materials
        else:
            exams = [line for line in invoice.line_items if line.code != "1"]
            assert [line.code for line in exams] == p["codes"]
            assert [(line.service_date-exams[0].service_date).days for line in exams] == p["days"]
            assert len({line.encounter_id for line in exams}) == len(p["days"])
            if p["consult"]:
                assert len(row["service_codes_by_visit"][0]) == 2
    replay = run_training_dataset(**settings, plan=read_plan((folder/"plan.json").read_bytes()))
    assert replay["invoices"] == report["invoices"]
    first, second = report["invoices"][:2]
    pdf = folder/"pairs"/first["files"]["pdf"]
    pdf.write_bytes((folder/"pairs"/second["files"]["pdf"]).read_bytes())
    (folder/"pairs"/second["files"]["json"]).unlink()
    assert {r["invoice"] for r in audit_batch(folder, report, cat)["errors"]} >= {
        first["invoice_number"], second["invoice_number"]}


def test_named_ai_rejects_unselected_case(options):
    calls = []
    def select(messages, schema):
        calls.append(json.loads(messages[-1]["content"]))
        return {"case_ids": ["entropium" if len(calls)==1 else "oxygen_series"]}
    report = run_training_dataset(**dict(options, count=2), case_ids=["oxygen_series","rhythm_review"],
                                  select=select, request="Three visits", model_name="test")
    assert len(calls) == report["planning_calls"] == 2
    assert {c["id"] for c in calls[0]["eligible_cases"]} == {"oxygen_series","rhythm_review"}
    assert report["coverage"]["cases"] == {"oxygen_series": 2}
    assert report["source"] == "ai"
