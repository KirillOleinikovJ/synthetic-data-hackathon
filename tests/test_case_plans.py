import json
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path
from zipfile import ZipFile

import pytest

import re
import zlib

from invoice_gen.assemble import assemble_invoice
from invoice_gen.catalog import load_catalog
from invoice_gen.export_pdf import write_invoice_pdf
from invoice_gen.llm_client import LLMGenerationError, request_case_plan
from invoice_gen.validators import ValidationError
from invoice_gen.names import display_name, family_name, greeting_line, split_person
from invoice_gen.pipeline import UnsupportedScenarioRequest, run_batch
from invoice_gen.plans import CasePlan, PlanRejected, validate_plan
from invoice_gen.pricing import einfachsatz_from_points, line_amount
from invoice_gen.rule_based import rule_based_plan
from invoice_gen.scenarios import load_scenarios

ROOT = Path(__file__).resolve().parents[1]
CATALOG = load_catalog(ROOT / "data" / "service_catalog.json")
LIBRARY = load_scenarios(ROOT / "data" / "demo_scenarios.json")
START = date(2026, 1, 6)
END = date(2026, 3, 3)


def _valid_plan() -> CasePlan:
    return rule_based_plan(LIBRARY.by_id("dermatochalasis_bds"), __import__("random").Random(1), variation=1)


def test_unknown_code_is_rejected():
    plan = _valid_plan()
    plan.events.append(plan.events[0].model_copy(update={"code": "9999"}))
    errors = validate_plan(plan, LIBRARY.by_id("dermatochalasis_bds"), period_start=START, period_end=END)
    assert any("9999" in item for item in errors)


def test_incompatible_exam_codes_are_rejected():
    plan = _valid_plan()
    other = "5" if all(event.code != "5" for event in plan.events) else "6"
    present = "6" if other == "5" else "5"
    if all(event.code != present for event in plan.events):
        plan.events.append(plan.events[0].model_copy(update={"code": present, "day_offset": 0}))
    plan.events.append(plan.events[0].model_copy(update={"code": other, "day_offset": 0}))
    errors = validate_plan(plan, LIBRARY.by_id("dermatochalasis_bds"), period_start=START, period_end=END)
    assert any("5" in item and "6" in item for item in errors)


def test_date_after_period_is_rejected():
    plan = _valid_plan()
    plan.events[0] = plan.events[0].model_copy(update={"day_offset": 90})
    errors = validate_plan(plan, LIBRARY.by_id("dermatochalasis_bds"), period_start=START, period_end=END)
    assert any("after the service period" in item or "before the consultation" in item or "after the operation" in item for item in errors)


def test_factor_outside_code_limit_is_rejected():
    plan = _valid_plan()
    plan.events[0] = plan.events[0].model_copy(update={"factor": Decimal("9")})
    errors = validate_plan(plan, LIBRARY.by_id("dermatochalasis_bds"), period_start=START, period_end=END)
    assert any("factor" in item and "1" == plan.events[0].code for item in errors)


def test_goae_rounding_matches_sample_ziffer_34():
    einfach = einfachsatz_from_points(300)
    assert einfach == Decimal("17.49")
    assert line_amount(einfach, Decimal("2.3"), Decimal("1")) == Decimal("40.23")


def test_rule_based_invoice_builds_json_amounts():
    scenario = LIBRARY.by_id("ptosis_bds")
    plan = rule_based_plan(scenario, __import__("random").Random(2), variation=2)
    invoice = assemble_invoice(
        plan,
        scenario,
        CATALOG,
        period_start=START,
        period_end=END,
        age_min=50,
        age_max=80,
        seed=2,
        mode="Rule-based demo",
    )
    assert invoice.issue_date >= max(item.service_date for item in invoice.line_items)
    assert "2007" not in [item.code for item in invoice.line_items] or all(
        item.service_date > next(row.service_date for row in invoice.line_items if row.code == "1306")
        for item in invoice.line_items
        if item.code == "2007"
    )


def test_runs_do_not_overwrite(tmp_path: Path):
    scenario_id = "entropium"
    first = run_batch(
        mode="rule-based",
        scenario_id=scenario_id,
        user_request="Unilateral entropion demo",
        count=1,
        period_start=START,
        period_end=END,
        age_min=40,
        age_max=80,
        seed=3,
        catalog=CATALOG,
        library=LIBRARY,
        output_root=tmp_path,
    )
    second = run_batch(
        mode="rule-based",
        scenario_id=scenario_id,
        user_request="Unilateral entropion demo",
        count=1,
        period_start=START,
        period_end=END,
        age_min=40,
        age_max=80,
        seed=4,
        catalog=CATALOG,
        library=LIBRARY,
        output_root=tmp_path,
    )
    assert first["run_dir"] != second["run_dir"]
    assert first["invoices"][0]["invoice_number"] != second["invoices"][0]["invoice_number"]
    assert Path(first["invoices"][0]["pdf"]).exists()
    assert Path(second["invoices"][0]["pdf"]).exists()
    assert "200" not in first["invoices"][0]["codes"]
    assert "200" not in second["invoices"][0]["codes"]


@pytest.mark.parametrize("seed", [None, -42, 0])
def test_rule_based_run_replays_invoice_exports(tmp_path: Path, seed: int | None):
    settings = {
        "mode": "rule-based",
        "scenario_id": "entropium",
        "scenario_ids": ["entropium", "ptosis_bds", "dermatochalasis_bds"],
        "user_request": "Outpatient eyelid demo",
        "count": 3,
        "period_start": START,
        "period_end": END,
        "age_min": 40,
        "age_max": 80,
        "catalog": CATALOG,
        "library": LIBRARY,
        "output_root": tmp_path,
    }
    first = run_batch(**settings, seed=seed)
    saved = json.loads((Path(first["run_dir"]) / "report.json").read_text(encoding="utf-8"))
    assert isinstance(saved["seed"], int)
    if seed is not None:
        assert saved["seed"] == seed
    assert saved["parameters"] == {
        "scenario_ids": settings["scenario_ids"],
        "count": settings["count"],
        "period_start": START.isoformat(),
        "period_end": END.isoformat(),
        "age_min": settings["age_min"],
        "age_max": settings["age_max"],
    }

    replay = run_batch(**settings, seed=saved["seed"])
    assert replay["run_dir"] != first["run_dir"]
    assert replay["checks"]["invoices_passing_implemented_rules"] == 3
    assert replay["checks"]["invoice_ids_unique"]
    patient_numbers = set()
    for before, after in zip(first["invoices"], replay["invoices"], strict=True):
        for extension in ("json", "pdf"):
            original_path = Path(before[extension])
            replay_path = Path(after[extension])
            assert original_path.name == replay_path.name
            assert original_path.read_bytes() == replay_path.read_bytes()
        invoice = json.loads(Path(after["json"]).read_text(encoding="utf-8"))
        assert invoice["patient"]["patient_number"] == invoice["patient_number"]
        patient_numbers.add(invoice["patient_number"])
    assert len(patient_numbers) == settings["count"]


def test_minimum_period_builds(tmp_path: Path):
    report = run_batch(
        mode="rule-based",
        scenario_id="dermatochalasis_bds",
        user_request="Outpatient eyelid demo",
        count=1,
        period_start=date(2026, 1, 6),
        period_end=date(2026, 1, 27),
        age_min=50,
        age_max=80,
        seed=1,
        catalog=CATALOG,
        library=LIBRARY,
        output_root=tmp_path,
    )
    assert report["checks"]["invoices_passing_implemented_rules"] == 1


def test_unsupported_request_writes_nothing(tmp_path: Path):
    with pytest.raises(UnsupportedScenarioRequest):
        run_batch(
            mode="rule-based",
            scenario_id="dermatochalasis_bds",
            user_request="Bitte einen Zahnarzt-Fall erzeugen",
            count=1,
            period_start=START,
            period_end=END,
            age_min=50,
            age_max=80,
            seed=1,
            catalog=CATALOG,
            library=LIBRARY,
            output_root=tmp_path,
        )
    assert list(tmp_path.rglob("*")) == []


class _GoodClient:
    def complete(self, messages):
        plan = rule_based_plan(LIBRARY.by_id("dermatochalasis_bds"), __import__("random").Random(1), variation=1)
        return plan.model_dump(mode="json")


def test_mock_llm_writes_checked_invoice(tmp_path: Path):
    report = run_batch(
        mode="llm",
        scenario_id="dermatochalasis_bds",
        user_request="Outpatient eyelid demo",
        count=1,
        period_start=START,
        period_end=END,
        age_min=50,
        age_max=80,
        seed=1,
        catalog=CATALOG,
        library=LIBRARY,
        output_root=tmp_path,
        client=_GoodClient(),
        model_name="mock-model",
    )
    assert report["mode"] == "LLM"
    assert report["checks"]["llm_schema_pass_rate"] == 1.0
    assert report["model"] == "mock-model"
    assert Path(report["invoices"][0]["json"]).exists()


class _DownClient:
    def complete(self, messages):
        raise RuntimeError("API unavailable")


class _BadClient:
    def complete(self, messages):
        return {"diagnosis_id": "nope"}


def test_api_error_is_not_replaced_with_a_template(tmp_path: Path):
    with pytest.raises(RuntimeError, match="API unavailable"):
        run_batch(
            mode="llm",
            scenario_id="dermatochalasis_bds",
            user_request="Outpatient eyelid demo",
            count=1,
            period_start=START,
            period_end=END,
            age_min=50,
            age_max=80,
            seed=1,
            catalog=CATALOG,
            library=LIBRARY,
            output_root=tmp_path,
            client=_DownClient(),
            model_name="mock",
        )
    assert list(tmp_path.rglob("*.pdf")) == []


def test_invalid_llm_payload_stops_after_corrections(tmp_path: Path):
    with pytest.raises(LLMGenerationError):
        request_case_plan(
            _BadClient(),
            user_request="Outpatient eyelid demo",
            scenario=LIBRARY.by_id("dermatochalasis_bds"),
            catalog=CATALOG,
            library=LIBRARY,
            period_start=START,
            period_end=END,
            age_min=50,
            age_max=80,
            invoice_index=1,
            invoice_count=1,
        )


def test_family_name_ignores_degree_suffix():
    assert family_name("Alida Weihmann B.Sc.") == "Weihmann"
    assert family_name("Dr. Marta Klein M.Sc.") == "Klein"
    person = split_person("Alida Junken B.Eng.")
    assert person.last_name == "Junken"
    assert split_person("Giesela Stey MBA.").last_name == "Stey"
    assert split_person("Giesela Stey MBA.").academic_title == "MBA."
    assert person.academic_title == "B.Eng."
    assert person.first_name == "Alida"
    assert greeting_line("Frau", person.last_name) == "Sehr geehrte Frau Junken,"
    assert greeting_line("Herr", "Kraus") == "Sehr geehrter Herr Kraus,"
    titled = split_person("Univ.Prof. Fernando Albers B.Eng.")
    assert titled.first_name == "Fernando"
    assert titled.last_name == "Albers"
    assert titled.academic_title == "Univ.Prof. B.Eng."
    assert display_name(titled) == "Univ.Prof. Fernando Albers, B.Eng."
    assert greeting_line("Herr", titled.last_name) == "Sehr geehrter Herr Albers,"


def test_consultation_and_preop_need_separate_encounters():
    plan = _valid_plan()
    for index, event in enumerate(plan.events):
        if event.code == "34":
            plan.events[index] = event.model_copy(update={"encounter_id": "d0", "day_offset": 0})
    errors = validate_plan(plan, LIBRARY.by_id("dermatochalasis_bds"), period_start=START, period_end=END)
    assert any("1 and 34" in item for item in errors)


def test_separate_encounters_may_share_a_calendar_day():
    plan = _valid_plan()
    for index, event in enumerate(plan.events):
        if event.code == "34":
            plan.events[index] = event.model_copy(update={"encounter_id": "d7", "day_offset": 0})
    errors = validate_plan(plan, LIBRARY.by_id("dermatochalasis_bds"), period_start=START, period_end=END)
    assert not any("1 and 34" in item for item in errors)


def test_threshold_justification_is_not_kept_at_or_below_2_3():
    scenario = LIBRARY.by_id("entropium")
    plan = rule_based_plan(scenario, __import__("random").Random(2), variation=2)
    plan.events[0] = plan.events[0].model_copy(
        update={"factor_justification": "This visit took longer, but the factor stays at the threshold."}
    )
    invoice = assemble_invoice(
        plan,
        scenario,
        CATALOG,
        period_start=START,
        period_end=END,
        age_min=50,
        age_max=80,
        seed=2,
        mode="Rule-based demo",
    )
    first = next(item for item in invoice.line_items if item.code == "1")
    assert first.factor == Decimal("2.3")
    assert first.factor_justification is None


def test_factor_above_threshold_needs_a_case_specific_reason():
    plan = _valid_plan()
    for index, event in enumerate(plan.events):
        if event.code == "1311":
            plan.events[index] = event.model_copy(
                update={"factor": Decimal("3.5"), "factor_justification": "Erhoehter Zeitaufwand"}
            )
    errors = validate_plan(plan, LIBRARY.by_id("dermatochalasis_bds"), period_start=START, period_end=END)
    assert any("justification" in item for item in errors)


class _SameVisitClient:
    def complete(self, messages):
        plan = _valid_plan()
        plan.events = [
            event.model_copy(update={"encounter_id": "d0", "day_offset": 0}) if event.code == "34" else event
            for event in plan.events
        ]
        return plan.model_dump(mode="json")


def test_rejected_plan_is_not_exported(tmp_path: Path):
    with pytest.raises(LLMGenerationError):
        run_batch(
            mode="llm",
            scenario_id="dermatochalasis_bds",
            user_request="Outpatient eyelid demo",
            count=1,
            period_start=START,
            period_end=END,
            age_min=50,
            age_max=80,
            seed=1,
            catalog=CATALOG,
            library=LIBRARY,
            output_root=tmp_path,
            client=_SameVisitClient(),
            model_name="mock",
        )
    assert list(tmp_path.rglob("*.pdf")) == []
    assert list(tmp_path.rglob("*.json")) == []


def test_mixed_batch_covers_selected_scenarios(tmp_path: Path):
    report = run_batch(
        mode="rule-based",
        scenario_id="dermatochalasis_bds",
        scenario_ids=["dermatochalasis_bds", "entropium", "ptosis_bds"],
        user_request="Synthetic outpatient eyelid cases",
        count=3,
        period_start=START,
        period_end=END,
        age_min=50,
        age_max=80,
        seed=5,
        catalog=CATALOG,
        library=LIBRARY,
        output_root=tmp_path,
    )
    assert report["checks"]["distinct_scenarios"] == 3
    assert report["mode"] == "Rule-based demo"
    assert "100%" not in report["checks"]["note"]


def test_ent_and_ophthalmology_export_with_separate_specialties(tmp_path: Path):
    report = run_batch(
        mode="rule-based",
        scenario_id="ent_audiometry",
        scenario_ids=["ent_audiometry", "ptosis_bds"],
        user_request="Synthetic outpatient cases",
        count=4,
        period_start=START,
        period_end=END,
        age_min=45,
        age_max=85,
        seed=42,
        catalog=CATALOG,
        library=LIBRARY,
        output_root=tmp_path,
    )
    expected = {"requested": 2, "passed": 2, "failed": 0, "not_processed": 0, "pass_rate": 1.0}
    saved = json.loads((Path(report["run_dir"]) / "report.json").read_text(encoding="utf-8"))
    assert saved["quality"]["by_scenario"] == {"ent_audiometry": expected, "ptosis_bds": expected}
    assert saved["quality"]["invoices_exported"] == 4
    for entry in report["invoices"]:
        invoice = json.loads(Path(entry["json"]).read_text(encoding="utf-8"))
        if entry["scenario_id"] == "ent_audiometry":
            assert entry["codes"] == ["1", "1403"]
            assert invoice["provider"]["specialty"] == "Hals-Nasen-Ohrenheilkunde"
            assert "keine Diagnose" in invoice["diagnosis"]
            assert invoice["line_items"][1]["einfachsatz_eur"] == "9.21"
            assert invoice["line_items"][1]["factor"] == "1.8"
            assert invoice["totals"]["gross_eur"] == "27.30"
            assert len({row["encounter_id"] for row in invoice["line_items"]}) == 1
            assert "Tonschwellenaudiometrie" in _pdf_text(Path(entry["pdf"]))
        else:
            assert invoice["provider"]["specialty"] == "Augenheilkunde"


def test_quality_shows_corrected_schema_and_scenario_errors(tmp_path: Path):
    class CorrectedClient:
        def __init__(self):
            self.responses = iter([_BadClient(), _SameVisitClient(), _GoodClient()])

        def complete(self, messages):
            return next(self.responses).complete(messages)

    report = run_batch(
        mode="llm",
        scenario_id="dermatochalasis_bds",
        user_request="Outpatient eyelid demo",
        count=1,
        period_start=START,
        period_end=END,
        age_min=50,
        age_max=80,
        seed=1,
        catalog=CATALOG,
        library=LIBRARY,
        output_root=tmp_path,
        client=CorrectedClient(),
    )
    case = report["quality"]["cases"][0]
    assert case["status"] == "passed"
    assert [(issue["stage"], issue["attempt"]) for issue in case["issues"]] == [
        ("llm_schema", 1), ("scenario_rules", 2)
    ]
    assert any("encounter" in error for error in case["issues"][1]["errors"])
    assert report["checks"]["corrected_after_retry"] == 1


def test_failed_catalog_check_reports_skipped_cases_and_exports_nothing(tmp_path: Path):
    catalog = replace(CATALOG, services=tuple(row for row in CATALOG.services if row.code != "1403"))
    with pytest.raises(PlanRejected, match="1403") as exc:
        run_batch(
            mode="rule-based",
            scenario_id="ent_audiometry",
            scenario_ids=["ent_audiometry", "ptosis_bds"],
            user_request="Outpatient demo",
            count=2,
            period_start=START,
            period_end=END,
            age_min=50,
            age_max=80,
            seed=1,
            catalog=catalog,
            library=LIBRARY,
            output_root=tmp_path,
        )
    quality = exc.value.quality
    assert quality["invoices_exported"] == 0
    assert quality["by_scenario"]["ent_audiometry"]["pass_rate"] == 0.0
    assert quality["by_scenario"]["ptosis_bds"]["pass_rate"] is None
    assert quality["by_scenario"]["ptosis_bds"]["not_processed"] == 1
    assert quality["cases"][0]["issues"][0]["stage"] == "catalog"
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("formats", [("pdf",), ("json",), ("pdf", "json")])
def test_selected_invoice_formats_and_evidence(tmp_path: Path, formats: tuple[str, ...]):
    from app import _zip_run
    from io import BytesIO
    report = run_batch(
        mode="rule-based", scenario_id="ent_audiometry", user_request="Outpatient audiometry",
        count=1, period_start=START, period_end=START, age_min=45, age_max=85, seed=42,
        catalog=CATALOG, library=LIBRARY, output_root=tmp_path, export_formats=formats,
    )
    run_dir = Path(report["run_dir"])
    item = report["invoices"][0]
    assert set(report["export_formats"]) == set(formats)
    assert set(item["files"]) == set(formats)
    assert {path.suffix for path in run_dir.iterdir() if path.name != "report.json"} == {
        f".{kind}" for kind in formats
    }
    with ZipFile(BytesIO(_zip_run(run_dir))) as archive:
        assert set(archive.namelist()) == set(item["files"].values())
    checks = report["quality"]["validation_checks"]
    assert checks["official_source"] == {"checked": 1, "passed": 1, "failed": 0}
    assert {key for key in checks if key.endswith("_export")} == {f"{kind}_export" for kind in formats}


def test_wrong_local_points_fail_official_source_comparison(tmp_path: Path):
    incorrect_services = tuple(
        replace(item, points=159, einfachsatz_eur=Decimal("9.27")) if item.code == "1403" else item
        for item in CATALOG.services
    )
    with pytest.raises(ValidationError, match="9.21 from Anlage points") as exc:
        run_batch(
            mode="rule-based", scenario_id="ent_audiometry", user_request="Outpatient audiometry",
            count=1, period_start=START, period_end=START, age_min=45, age_max=85, seed=42,
            catalog=replace(CATALOG, services=incorrect_services), library=LIBRARY, output_root=tmp_path,
        )
    groups = exc.value.quality["validation_checks"]
    assert groups["invoice_amounts"]["passed"] == 1
    assert groups["official_source"]["failed"] == 1
    assert list(tmp_path.iterdir()) == []


def test_ent_template_rejects_old_factor_and_validator_rejects_incompatible_codes():
    from invoice_gen.validators import check_goae_constraints

    scenario = LIBRARY.by_id("ent_audiometry")
    plan = rule_based_plan(scenario, __import__("random").Random(42), variation=42)
    invalid = plan.model_copy(update={
        "events": [plan.events[0], plan.events[1].model_copy(update={"factor": Decimal("2.3")})]
    })
    assert any("1403 factor 2.3 is outside" in error for error in validate_plan(
        invalid, scenario, period_start=START, period_end=START,
    ))
    invoice = assemble_invoice(
        plan, scenario, CATALOG, period_start=START, period_end=START,
        age_min=45, age_max=85, seed=42, mode="Rule-based demo",
    )
    exam = invoice.line_items[1]
    unreasoned = invoice.model_copy(update={
        "line_items": [invoice.line_items[0], exam.model_copy(update={"factor": Decimal("2.0")})]
    })
    assert any("justification" in error for error in check_goae_constraints(unreasoned, CATALOG))
    simple_test = replace(CATALOG.by_code()["1403"], code="1400", points=76)
    contradictory = invoice.model_copy(update={
        "line_items": [*invoice.line_items, exam.model_copy(update={
            "code": "1400", "einfachsatz_eur": Decimal("4.43"),
        })]
    })
    errors = check_goae_constraints(contradictory, replace(CATALOG, services=(*CATALOG.services, simple_test)))
    assert any("Anlage J excludes ['1400'] alongside ['1403']" in error for error in errors)


def _pdf_text(path: Path) -> str:
    raw = path.read_bytes()
    chunks = []
    for match in re.finditer(rb"/Length\s+(\d+)\s*>>\s*stream\r?\n", raw):
        start = match.end()
        blob = raw[start : start + int(match.group(1))]
        try:
            blob = zlib.decompress(blob)
        except zlib.error:
            pass
        chunks.append(blob.decode("latin-1", "replace"))
    return "\n".join(chunks)


def test_pdf_greeting_and_full_description(tmp_path: Path):
    scenario = LIBRARY.by_id("dermatochalasis_bds")
    plan = rule_based_plan(scenario, __import__("random").Random(1), variation=1)
    invoice = assemble_invoice(
        plan,
        scenario,
        CATALOG,
        period_start=START,
        period_end=END,
        age_min=50,
        age_max=80,
        seed=1,
        mode="Rule-based demo",
    )
    invoice.patient.salutation = "Frau"
    invoice.patient.first_name = "Alida"
    invoice.patient.last_name = "Junken"
    invoice.patient.academic_title = "B.Eng."
    invoice.patient.full_name = "Alida Junken, B.Eng."
    invoice.line_items[0].description = (
        "Spaltlampenmikroskopie der vorderen und mittleren Augenabschnitte einschließlich Hruby-Linse"
    )
    path = tmp_path / "invoice.pdf"
    write_invoice_pdf(invoice, path)
    text = _pdf_text(path)
    assert "Sehr geehrte Frau Junken," in text
    assert "geehrte/r" not in text
    assert "d0" in text
    assert "Hruby-Linse" in text
    assert "..." not in text
    assert "75 Minuten" in text
