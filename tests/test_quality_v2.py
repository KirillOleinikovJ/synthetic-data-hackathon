from collections import Counter
from datetime import date
import json
from pathlib import Path
from zipfile import ZipFile

import pytest
from streamlit.testing.v1 import AppTest

from invoice_gen import analytics as an, batch_extract
from invoice_gen.assessment import compare, evidence
from invoice_gen.batch_review import audit_batch
from invoice_gen.catalog import load_catalog
from invoice_gen.export_pdf import ALL_LAYOUTS
from invoice_gen.scenarios import load_scenarios
from invoice_gen.strategy import Settings
from invoice_gen.training import run_training_dataset, training_offerings
from ui.model_runs import compatible

ROOT = Path(__file__).resolve().parents[1]


def test_statistics():
    assert an.stats([])["evenness"] is None
    assert an.stats([None, ""])["missing"] == 1
    assert an.stats([2] * 6)["constant"]
    assert an.stats([1] * 3)["evenness"] == 0
    s = an.stats([1, 2, 3, 4, 5, 6, None])
    assert s["evenness"] == pytest.approx(1)
    assert s["share"] == 1 / 6 and s["top5"] == 5 / 6 and s["rare"] == 6
    assert an.generic([{"car": ["BMW"]}, {}])["car"]["missing"] == 0.5
    assert an.generic([]) == {}


def test_sparse_and_correlated():
    x = [0, 1] * 100
    assert an.association(x, x) == pytest.approx(1)
    assert an.association(x, [0, 0, 1, 1] * 50) == 0
    assert an.association([1, 2], [1, 2]) is None
    c = an.coverage(["1", "2"], Counter({"1": 2, "3": 3}))
    assert c["missing"] == ["2"] and c["extra"] == ["3"]
    assert c["share"] == 0.5 and c["rare"] == ["1"]
    assert an.coverage([], Counter()) is None


def test_evidence():
    r = dict(count=2, invoices=[{}, {}])
    assert evidence(r, {})[0]["Status"] == "Nicht geprüft"
    for info, label in [
        ({"passed": 1}, "Nachweis fehlt"),
        ({"failed": 1}, "Fehler"),
        ({"passed": 2}, "Bestanden"),
    ]:
        assert evidence(r, {"evidence": {"required_fields": info}})[0]["Status"] == label


def test_calendar():
    start, end = date(2026, 1, 3), date(2026, 1, 4)
    with pytest.raises(ValueError):
        Settings().calendar(start, end)
    assert Settings(sunday=True).calendar(start, end) == [1]
    assert Settings(saturday=True, sunday=True, min_gap=2).calendar(start, end) == [0]
    with pytest.raises(ValueError):
        Settings(due=start, issue=end)
    with pytest.raises(ValueError):
        Settings(factors=["5.0"])


@pytest.fixture
def config(tmp_path):
    catalog = load_catalog(ROOT / "data/service_catalog.json")
    library = load_scenarios(ROOT / "data/demo_scenarios.json")
    quotas = {k: 4 for k in training_offerings(catalog, library)}
    layouts = list(ALL_LAYOUTS)[:2]
    return dict(
        catalog=catalog,
        library=library,
        output_root=tmp_path / "runs",
        count=16,
        period_start=date(2026, 1, 1),
        period_end=date(2026, 3, 3),
        seed=42,
        quotas=quotas,
        requirements=dict(count=16, quotas=quotas),
        document_layouts=layouts,
        sampling=dict(holidays=["2026-01-01"], layout_counts=dict(zip(layouts, [11, 5]))),
    )


def test_parallel_and_calendar(config):
    a, b = [run_training_dataset(**config, workers=w) for w in (1, 2)]
    folder = Path(a["run_dir"])
    archive = folder / "invoices.zip"
    assert archive.read_bytes() == (Path(b["run_dir"]) / archive.name).read_bytes()
    with ZipFile(archive) as z:
        assert z.testzip() is None
    assert b["timing"]["workers"] == 2
    assert a["invoices"] == b["invoices"]
    assert len({r["invoice_number"] for r in a["invoices"]}) == 16
    assert a["coverage"]["specialties"] == config["quotas"]
    assert a["coverage"]["layouts"] == config["sampling"]["layout_counts"]
    for row, d in an.records(folder):
        assert d["service_until"] <= d["issue_date"] <= d["payment_due_date"]
        assert all(
            date.fromisoformat(x["service_date"]).weekday() < 5 and x["service_date"] != "2026-01-01"
            for x in d["line_items"]
        )
    analysis = an.analyse(folder, a)
    assert not any(row["Bewertung"] == "Abweichung" for row in compare(a, analysis))
    assert analysis["fields"]["Rechnungsdatum"]["distinct"] > 1
    assert analysis["fields"]["Zahlungsziel"]["distinct"] > 1
    base = an.baseline(folder)
    assert base["train"] + base["test"] <= 16 and base["test"] > 0
    c = run_training_dataset(**dict(config, seed=43))
    assert c["invoices"] != a["invoices"]
    assert [r["layout"] for r in c["invoices"]] != [r["layout"] for r in a["invoices"]]


def test_fixed_and_corrupt(config):
    config["sampling"].update(issue="2026-03-04", due="2026-04-04")
    r = run_training_dataset(**config)
    folder = Path(r["run_dir"])
    a = an.analyse(folder, r)
    assert a["fields"]["Rechnungsdatum"]["constant"]
    assert any(x["Stufe"] == "Hinweis" and x["Feld"] == "Rechnungsdatum" for x in a["findings"])
    (folder / "manifest.jsonl").unlink()
    (folder / "invoices.zip").write_bytes(b"bad")
    progress = []
    q = audit_batch(folder, r, config["catalog"], on_check=lambda done, total: progress.append((done, total)))
    assert progress[-1] == (16, 16)
    assert q["evidence"]["manifest"]["failed"] == q["evidence"]["archive"]["failed"] == 1


def test_cancel(config):
    with pytest.raises(ValueError, match="abgebrochen"):
        run_training_dataset(**config, cancel=lambda: True)
    assert not list(config["output_root"].glob("*"))


def test_archive():
    path = ROOT / "examples/extraction-study/dataset.zip"
    with ZipFile(path) as z:
        a = an.analyse(path, json.loads(z.read("report.json")))
    assert a["n"] == 600 and a["fields"]["Menge"]["n"] == 2756
    assert a["fields"]["Rechnungsdatum"]["constant"] and a["duplicates"] == 28


def test_live_mock(config, tmp_path):
    r = run_training_dataset(**config)
    folder, row = Path(r["run_dir"]), r["invoices"][0]
    path = tmp_path / "result.json"
    messages = []

    def invalid(prompt, schema):
        messages.append(prompt[-1]["content"])
        return {}

    def timeout(*args):
        raise TimeoutError

    one = batch_extract.step(folder, row, path, invalid)
    two = batch_extract.step(folder, row, path, timeout)
    assert len(messages) == 2 and row["invoice_number"] in messages[0]
    assert "sha256" not in messages[0] and "scenario_id" not in messages[0]
    assert one["failure"] != two["failure"]
    assert batch_extract.score(folder, [row], [one])["success"] == 0
    result = batch_extract.step(folder, row, path)
    assert batch_extract.score(folder, [row], [result])["exact"] == 1
    aligned = an.aligned_baseline(
        folder, [row["invoice_number"]], batch_extract.score(folder, [row], [result])["details"]
    )
    assert aligned["train"] < 16 and all(x["actual"] == 1 for x in aligned["results"])
    assert an.aligned_baseline(folder, [x["invoice_number"] for x in r["invoices"]], []) is None
    from decimal import Decimal

    pred = result["prediction"]
    pred["gross_eur"] = str(batch_extract.number(pred["gross_eur"]) + Decimal(".01"))
    assert not batch_extract.score(folder, [row], [result])["exact"]
    assert batch_extract.score(folder, [row], [result], tolerance="0.01")["exact"]


def test_comparison():
    a = dict(
        fingerprint="abc",
        ids=["one"],
        extended=False,
        variant=False,
        tolerance="0",
        prompt="v3",
        ocr=False,
        timeout=120,
        attempt_limit=2,
    )
    assert compatible(a, dict(a, model="other"))
    for key in a:
        assert not compatible(a, dict(a, **{key: "x"}))


def test_four_views_and_rules(tmp_path):
    src = f"""
from pathlib import Path
from invoice_gen.catalog import load_catalog
from ui.quality import page
page(Path({str(tmp_path)!r}),load_catalog(Path("data/service_catalog.json")))
"""
    a = AppTest.from_string(src, default_timeout=45).run()
    assert not a.exception
    for name in ("Datenvielfalt", "Datenqualität", "Modellevaluation"):
        a.get("segmented_control")[0].set_value(name).run()
        assert not a.exception
    next(b for b in a.button if b.label == "Evaluation starten").click().run()
    assert not a.exception and list(tmp_path.glob("extractions/*/*/result.json"))


def test_medical_workflow(tmp_path):
    src = f"""
from pathlib import Path
from invoice_gen.catalog import load_catalog
from invoice_gen.scenarios import load_scenarios
from invoice_gen.request_ui import create
create(load_catalog(Path("data/service_catalog.json")),load_scenarios(Path("data/demo_scenarios.json")),Path({str(tmp_path)!r}))
"""
    a = AppTest.from_string(src, default_timeout=45).run()
    for label in ("Generierungsplan erstellen", "Datensatz generieren"):
        assert not a.exception and not a.error
        next(b for b in a.button if b.label == label).click().run()
    assert not a.exception and not a.error
    assert (Path(a.session_state["current"]) / "invoices.zip").is_file()
    assert any(b.label == "Ergebnisse analysieren" for b in a.button)


def test_render_buffer_bound(monkeypatch):
    from invoice_gen import render_jobs
    import itertools

    observed = []

    def stream():
        for i in range(1000):
            observed.append(i)
            yield i, i, "letter"

    monkeypatch.setattr(render_jobs, "render", lambda job: job)
    it = render_jobs.render_ordered(stream(), 1)
    assert len(list(itertools.islice(it, 10))) == 10
    assert len(observed) == 10
    it.close()


def test_goal_and_eligibility(config):
    config["sampling"].update(target=80, intervention_percent=100)
    r = run_training_dataset(**config)
    a = an.analyse(Path(r["run_dir"]), r)
    assert not a["codes"]["extra"]
    assert a["extras"]["Material"] == 4
    assert a["n"] == 16
    assert len(r["eligible"]["profiles"]) < 51


def test_bad_plan_and_evidence(config):
    config["sampling"]["layout_counts"] = {config["document_layouts"][0]: 1}
    with pytest.raises(ValueError, match="Layoutmengen"):
        run_training_dataset(**config)


def test_extended_scope(config):
    report = run_training_dataset(**config)
    folder = Path(report["run_dir"])
    row, ref = next(an.records(folder))
    attempt = batch_extract.step(folder, row, folder / "attempt.json")
    p = attempt["prediction"]
    p.update(
        issue_date=ref["issue_date"],
        payment_due_date=ref["payment_due_date"],
        patient_name=ref["patient"]["full_name"],
        birth_date=ref["patient"]["birth_date"],
        diagnosis=ref["diagnosis"],
        specialty=ref["provider"]["specialty"],
        materials=ref["materials"],
    )
    assert batch_extract.score(folder, [row], [attempt], extended=True)["exact"] == 1
    p["issue_date"] = "1999-12-31"
    assert batch_extract.score(folder, [row], [attempt], extended=True)["exact"] == 0
    assert batch_extract.score(folder, [row], [attempt])["exact"] == 1
