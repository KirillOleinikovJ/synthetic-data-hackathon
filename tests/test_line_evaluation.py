import copy
import json
from pathlib import Path

import pytest

from invoice_gen.line_evaluation import FIELDS, decode, evaluate

DEMO = Path(__file__).resolve().parents[1] / "examples/line_evaluation"


@pytest.fixture
def case():
    ref = decode((DEMO / "invoice.json").read_bytes())
    return ref, {"invoice_number": ref["invoice_number"],
                 "line_items": [{f: line[f] for f in FIELDS} for line in ref["line_items"]]}


def test_identical_and_repeated_codes(case):
    ref, pred = case
    assert len({r["code"] for r in pred["line_items"]}) < len(pred["line_items"])
    report = evaluate([ref], pred)
    assert report["code_f1"] == report["exact_lines"] == report["exact_invoices"] == 1


def test_amount_swap_does_not_pass_on_code_match(case):
    ref, pred = case
    a,b = pred["line_items"][:2]
    a["line_total_eur"], b["line_total_eur"] = b["line_total_eur"], a["line_total_eur"]
    report = evaluate([ref], pred)
    assert report["code_f1"] == 1 and report["counts"]["incorrect"] == 2
    assert report["field_errors"]["line_total_eur"] == 2 and report["exact_invoices"] == 0


@pytest.mark.parametrize("extra", [True, False])
def test_gap_with_duplicate_code(case, extra):
    ref, pred = case
    rows = pred["line_items"]
    if extra:
        rows.insert(1, copy.deepcopy(rows[0]))
    else:
        del rows[0]
    report = evaluate([ref], pred)
    assert report["counts"]["extra" if extra else "missing"] == 1
    assert report["counts"]["incorrect"] == 0
    assert report["code_f1"] < 1


def test_amount_tolerance_and_decimal_comma(case):
    ref, pred = case
    pred["line_items"][0].update(service_date="12.01.2026", line_total_eur="23,32")
    assert evaluate([ref], pred)["counts"]["incorrect"] == 1
    assert evaluate([ref], pred, "0.01")["exact_lines"] == 1


@pytest.mark.parametrize(("field","bad"), [("code",1409), ("factor",""), ("quantity",False),
                                          ("service_date","12/01/26"), ("line_total_eur",None)])
def test_invalid_fields(case, field, bad):
    ref, pred = case
    pred["line_items"][1][field] = bad
    with pytest.raises(ValueError, match=field):
        evaluate([ref], pred)


def test_missing_unknown_and_bad_json(case):
    ref, pred = case
    del pred["line_items"][0]["factor"]
    with pytest.raises(ValueError, match="factor"):
        evaluate([ref], pred)
    pred.update(invoice_number="unknown",line_items=[])
    with pytest.raises(ValueError, match="Неизвестный"):
        evaluate([ref], pred)
    with pytest.raises(ValueError, match="JSON"):
        decode("{")


def test_explicit_positions_and_missing_document(case):
    ref, pred = case
    for i, row in enumerate(pred["line_items"],1):
        row.update(page=1, row_number=i)
    pred["line_items"].reverse()
    other = dict(ref, invoice_number="another")
    report = evaluate([ref,other], {"invoices":[pred]})
    assert report["exact_invoices"] == 0.5 and report["counts"]["missing"] == 4


def test_demo_screen():
    from streamlit.testing.v1 import AppTest
    app = AppTest.from_file(str(DEMO.parents[1] / "app.py"), default_timeout=45).run()
    app.get("segmented_control")[0].set_value("Qualität & Evaluation").run()
    app.get("segmented_control")[1].set_value("Modellevaluation").run()
    app.selectbox[1].select("Gespeichertes Beispiel").run()
    app.radio[0].set_value("Qwen · Einzelbeleg").run()
    next(b for b in app.button if b.label=="Bewertung starten").click().run()
    assert not app.exception and app.metric[0].value == "100.0%"
    assert app.metric[1].value == "0.0%"


def test_score_history_keeps_independent_runs_and_cohorts(tmp_path,case):
    from invoice_gen.batch_review import save_score
    ref,pred = case
    report = evaluate([ref],pred)
    first, second = [save_score(tmp_path, model, "demo", [ref], {}, report) for model in ["A","B"]]
    a,b = [json.loads(p.read_bytes()) for p in (first,second)]
    assert first != second and a["cohort"] == b["cohort"] and b["model"] == "B"
    assert a["parameters"] == b["parameters"] and a["breakdown"]["scenario"]
    ref = dict(ref, invoice_number="changed")
    pred = dict(pred, invoice_number="changed")
    third = save_score(tmp_path, "A", "other", [ref], {}, evaluate([ref],pred))
    assert json.loads(third.read_bytes())["cohort"] != a["cohort"]
