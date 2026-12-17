"""Regression tests for the explicit visit schema, printed columns and saved demo."""
import hashlib
import json
from copy import deepcopy
from pathlib import Path

import pytest

from invoice_gen.batch_review import audit_batch, inspect_pair
from invoice_gen.case_profiles import VisitProfile, compile_visits
from invoice_gen.catalog import load_catalog
from invoice_gen.export_pdf import write_invoice_pdf
from invoice_gen.models import Invoice
from invoice_gen.scenarios import load_scenarios
from invoice_gen.training import training_offerings

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT/"examples/visit-batch"
CAT = load_catalog(ROOT/"data/service_catalog.json")
AREAS = training_offerings(CAT, load_scenarios(ROOT/"data/demo_scenarios.json"))
PROFILES = json.loads((ROOT/"data/diagnostic_visits.json").read_bytes())["cases"]


@pytest.mark.parametrize("problem", ["code","factor","quantity","missing-service","combination","days","label"])
def test_profile_rejects_bad_config(problem):
    case = deepcopy(PROFILES[0])
    visit = case["visits"][0]
    if problem == "days":
        case["visits"][1]["day"] = visit["day"]
    elif problem == "label":
        case["label"] = " "
    elif problem == "combination":
        visit["services"].append({"code":"652","quantity":1,"factor":"1.0"})
    elif problem == "missing-service":
        visit["services"].clear()
    else:
        visit["services"][0][problem] = {"code":"9999","factor":"2.3","quantity":2}[problem]
    with pytest.raises(ValueError):
        compile_visits(VisitProfile.model_validate(case),CAT,AREAS)


def test_all_demo_profiles_represent_actual_visits():
    report = json.loads((DEMO/"report.json").read_bytes())
    assert audit_batch(DEMO,report,CAT)["errors"] == []
    cases = {p["id"]:p for p in PROFILES}
    assert set(report["coverage"]["cases"]) == cases.keys()
    for row in report["invoices"]:
        invoice = Invoice.model_validate_json((DEMO/"pairs"/row["files"]["json"]).read_bytes())
        visits = cases[row["scenario"]]["visits"]
        first = invoice.line_items[0].service_date
        expected = [(v["day"],f"V{i}",s["code"],float(s["factor"]),s["quantity"])
                    for i,v in enumerate(visits,1) for s in sorted(v["services"],key=lambda s:s["code"])]
        assert [((l.service_date-first).days,l.encounter_id,l.code,float(l.factor),l.quantity)
                for l in invoice.line_items] == expected


def test_wrong_printed_code_with_same_total_and_updated_hash(tmp_path):
    record = json.loads((DEMO/"report.json").read_bytes())["invoices"][0]
    label = (DEMO/"pairs"/record["files"]["json"]).read_bytes()
    invoice = Invoice.model_validate_json(label)
    invoice.line_items[0].code = "9999"
    pdf = write_invoice_pdf(invoice,tmp_path/"changed.pdf",reproducible=True,layout=record["layout"]).read_bytes()
    record["sha256"]["pdf"] = hashlib.sha256(pdf).hexdigest()
    issues = inspect_pair(record,pdf,label,CAT,set())
    assert len(issues)==1 and "Gedruckte Positionen" in issues[0]


def test_forged_coverage_detected():
    report = json.loads((DEMO/"report.json").read_bytes())
    report["coverage"]["combinations"][0]["count"] += 1
    assert audit_batch(DEMO,report,CAT)["errors"]


def test_corrupt_manifest_structure_reports_failure():
    result = audit_batch(DEMO,{"invoices":[{}],"coverage":{}},CAT)
    assert result["errors"] and result["checked"] == 0
