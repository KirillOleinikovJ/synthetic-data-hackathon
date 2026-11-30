from datetime import date
from pathlib import Path
import json

import pytest

from invoice_gen.catalog import load_catalog
from invoice_gen.models import Invoice
from invoice_gen.pipeline import run_batch
from invoice_gen.scenarios import load_scenarios
from invoice_gen.validators import check_goae_constraints

ROOT = Path(__file__).resolve().parents[1]
CAT = load_catalog(ROOT / "data/service_catalog.json")
LIB = load_scenarios(ROOT / "data/demo_scenarios.json")


def run(root, **kwargs):
    options = dict(mode="rule-based", seed=42, count=8, scenario_id="ecg", user_request="",
                   catalog=CAT, library=LIB, period_start=date(2026, 9, 1), period_end=date(2026, 10, 1),
                   age_min=55, age_max=55, output_root=root, export_formats=("json",))
    return run_batch(**(options | kwargs))


@pytest.mark.parametrize("profile", [s.id for s in LIB.scenarios if s.diagnostic])
def test_all_variants_and_visit_links(tmp_path, profile):
    codes = LIB.by_id(profile).one_of_codes
    report = run(tmp_path, scenario_id=profile, count=2 * len(codes))
    assert set(report["coverage"]["used_codes"]) == {"1", *codes}
    assert len(report["coverage"]["service_sets"]) == 2 * len(codes)
    for item in report["invoices"]:
        visit, = item["visits"]
        assert visit["patient_id"] == item["patient_id"] and visit["invoice_id"] == item["invoice_number"]
        assert [line["code"] for line in visit["services"]] == item["codes"]
        dob, day = map(date.fromisoformat, (item["birth_date"], visit["date"]))
        assert day.year - dob.year - ((day.month, day.day) < (dob.month, dob.day)) == 55


def test_service_choices_replay_and_forbidden_combo(tmp_path):
    report = run(tmp_path, diagnostic_consultation="without", export_formats=("pdf", "json"))
    replay = run(tmp_path, diagnostic_consultation="without", export_formats=("pdf", "json"))
    assert report["coverage"]["unused_codes"] == ["1"]
    for first, second in zip(report["invoices"], replay["invoices"], strict=True):
        for kind in ("pdf", "json"):
            assert Path(first[kind]).read_bytes() == Path(second[kind]).read_bytes()
    invoice = Invoice.model_validate_json(Path(report["invoices"][0]["json"]).read_bytes())
    row = invoice.line_items[0]
    invoice.line_items.append(row.model_copy(update={"code": "651" if row.code != "651" else "650"}))
    assert any("excludes separate charges" in e for e in check_goae_constraints(invoice, CAT))


class MockPlanner:
    def select_profiles(self, messages):
        inputs = json.loads(messages[1]["content"])
        assert "ecg" in inputs["profiles"] and "resting ECG" in inputs["request"]
        return {"profiles": ["ecg"] * inputs["count"]}

    def select_variant(self, messages):
        choices = json.loads(messages[1]["content"])["choices"]
        return {"variant": next(v["variant"] for v in choices if [e["code"] for e in v["services"]] == ["651"])}


def test_text_to_batch_plan_without_api(tmp_path):
    report = run(tmp_path, count=2, user_request="Only resting ECG, without consultation",
                 mode="llm", client=MockPlanner(), random_scenarios=True)
    assert report["parameters"]["scenario_selection"] == "validated_llm_profile_list"
    assert [r["codes"] for r in report["invoices"]] == [["651"], ["651"]]


def test_profile_planner_rejects_out_of_scope(tmp_path):
    class Invalid(MockPlanner):
        def select_profiles(self, messages):
            return {"profiles": ["ecg", "unreviewed"]}
    with pytest.raises(ValueError, match="eligible cases"):
        run(tmp_path, mode="llm", count=2, client=Invalid(), random_scenarios=True)
    assert not list(tmp_path.iterdir())


def test_changed_visit_reference_stops_export(tmp_path, monkeypatch):
    import invoice_gen.pipeline as pipeline
    original = pipeline.assemble_invoice

    def broken(*args, **kwargs):
        invoice = original(*args, **kwargs)
        invoice.line_items[0] = invoice.line_items[0].model_copy(update={"encounter_id": "wrong"})
        return invoice

    monkeypatch.setattr(pipeline, "assemble_invoice", broken)
    with pytest.raises(pipeline.ValidationError, match="visit identifiers") as exc:
        run(tmp_path, count=1)
    assert exc.value.quality["validation_checks"]["batch_links"]["failed"] == 1
    assert not list(tmp_path.iterdir())


def test_diagnostic_age_scope_and_consultation(tmp_path):
    with pytest.raises(ValueError, match="adult patients"):
        run(tmp_path, age_min=16)
    report = run(tmp_path, diagnostic_consultation="with")
    assert all(row["codes"].count("1") == 1 for row in report["invoices"])


def test_exact_targets_and_recipe_replay(tmp_path):
    from invoice_gen.recipes import DiagnosticRecipe

    targets = {"651": 3, "605": 1, "1409": 4}
    report = run(tmp_path, service_targets=targets, export_formats=("pdf", "json"))
    assert {row["code"]: row["observed"] for row in report["service_targets"]} == targets
    assert report["quality"]["validation_checks"]["service_target"]["passed"] == 8
    recipe = DiagnosticRecipe.model_validate_json(json.dumps(report["recipe"]))
    replay = recipe.generate(CAT, LIB, tmp_path)
    for original, copy in zip(report["invoices"], replay["invoices"], strict=True):
        for fmt in ("pdf", "json"):
            assert Path(original[fmt]).read_bytes() == Path(copy[fmt]).read_bytes()


@pytest.mark.parametrize("targets", [{"651": 7}, {"655": 8}, {"1": 8}, {"651": True}, {"605": -2}, {}])
def test_invalid_targets_leave_no_exports(tmp_path, targets):
    with pytest.raises(ValueError):
        run(tmp_path, service_targets=targets)
    assert not list(tmp_path.iterdir())


def test_recipe_rejects_other_tariff(tmp_path):
    from invoice_gen.recipes import DiagnosticRecipe

    report = run(tmp_path, service_targets={"650": 8})
    settings = dict(report["recipe"], tariff_sha256="different")
    recipe = DiagnosticRecipe.model_validate_json(json.dumps(settings))
    with pytest.raises(ValueError, match="tariff snapshot"):
        recipe.generate(CAT, LIB, tmp_path / "replay")
    assert not (tmp_path / "replay").exists()


def test_download_integrity_reports_each_difference(tmp_path):
    from io import BytesIO
    from zipfile import ZipFile

    from app import _zip_run
    from invoice_gen.integrity import verify_invoice_zip

    report = run(tmp_path, count=4, service_targets={"651": 4})
    assert all(row["Status"] == "Matches report"
               for row in verify_invoice_zip(BytesIO(_zip_run(Path(report["run_dir"]))), report))
    paths = [Path(i["json"]) for i in report["invoices"]]
    altered = BytesIO()
    with ZipFile(altered, "w") as archive:
        archive.writestr(paths[0].name, b"changed")
        archive.write(paths[1], paths[1].name)
        archive.write(paths[2], paths[2].name)
        with pytest.warns(UserWarning, match="Duplicate"):
            archive.write(paths[2], paths[2].name)
        archive.writestr("extra.txt", b"extra")
    assert {r["File"]: r["Status"] for r in verify_invoice_zip(altered, report)} == {
        paths[0].name: "Changed file", paths[1].name: "Matches report",
        paths[2].name: "Duplicate filename", paths[3].name: "Missing file",
        "extra.txt": "Unexpected file",
    }


def test_patient_timelines_are_linked_and_reproducible(tmp_path):
    from decimal import Decimal
    from invoice_gen.timelines import PatientTimeline, VisitStep

    steps = tuple(VisitStep(day_offset=day, code=code) for day, code in [(0, "651"), (7, "605"), (21, "651")])
    options = dict(timeline=PatientTimeline(patients=3, steps=steps), count=9,
                   diagnostic_consultation="without", export_formats=("pdf", "json"))
    first = run(tmp_path, **options)
    repeat = run(tmp_path, **options)
    assert first["quality"]["validation_checks"]["timeline_links"]["passed"] == 9
    assert first["patient_timelines"] == repeat["patient_timelines"]
    assert [r["sha256"] for r in first["invoices"]] == [r["sha256"] for r in repeat["invoices"]]
    patients = first["patient_timelines"]
    assert len(patients) == 3
    invoices = {i["invoice_number"]: json.loads(Path(i["json"]).read_text("utf8")) for i in first["invoices"]}
    assert len(invoices) == 9
    assert len({v["id"] for p in patients for v in p["visits"]}) == 9
    for p in patients:
        visits = p["visits"]
        dates = [date.fromisoformat(v["date"]) for v in visits]
        assert [(d - dates[0]).days for d in dates] == [0, 7, 21]
        assert [v["services"][0]["code"] for v in visits] == ["651", "605", "651"]
        identity = invoices[visits[0]["invoice_id"]]["patient"]
        assert all(invoices[v["invoice_id"]]["patient"] == identity for v in visits)
        assert Decimal(p["total_eur"]) == sum(Decimal(invoices[v["invoice_id"]]["totals"]["gross_eur"]) for v in visits)


@pytest.mark.parametrize("offsets", [(1, 3), (0, 0), (0, 15, 7), (0, 50)])
def test_invalid_patient_schedules_export_nothing(tmp_path, offsets):
    from invoice_gen.timelines import PatientTimeline, VisitStep

    with pytest.raises(ValueError):
        timeline = PatientTimeline(patients=1, steps=tuple(VisitStep(day_offset=n, code="651") for n in offsets))
        run(tmp_path, count=len(offsets), timeline=timeline, diagnostic_consultation="without")
    assert not list(tmp_path.iterdir())


def test_changed_returning_patient_rejected(tmp_path, monkeypatch):
    import invoice_gen.pipeline as pipeline
    from invoice_gen.timelines import PatientTimeline, VisitStep

    original = pipeline.assemble_invoice
    def altered(*args, **kwargs):
        invoice = original(*args, **kwargs)
        if kwargs["returning_patient"]:
            invoice.patient = invoice.patient.model_copy(update={"full_name": "Changed synthetic name"})
        return invoice
    monkeypatch.setattr(pipeline, "assemble_invoice", altered)
    settings = PatientTimeline(patients=1, steps=(VisitStep(day_offset=0, code="651"), VisitStep(day_offset=1, code="605")))
    with pytest.raises(pipeline.ValidationError, match="identity differs") as exc:
        run(tmp_path, count=2, timeline=settings, diagnostic_consultation="without")
    assert exc.value.quality["invoices_exported"] == 0
    assert not list(tmp_path.iterdir())
