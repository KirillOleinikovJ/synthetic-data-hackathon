import json
from pathlib import Path
from io import BytesIO
from datetime import date
import shutil

from streamlit.testing.v1 import AppTest
from pypdf import PdfReader
import pytest

from invoice_gen import benchmark, batch_extract, medical_v2
from invoice_gen.batch_review import audit_batch
from invoice_gen.scans import degrade
from invoice_gen.training import run_training_dataset
from invoice_gen.models import Invoice
from scripts.study_v2 import split

ROOT=Path(__file__).resolve().parents[1]
DEMO=ROOT/"examples/university"
CAT=benchmark.load_catalog(ROOT/"data/service_catalog.json")
LIB=benchmark.load_scenarios(ROOT/"data/demo_scenarios.json")
REPORT=json.loads((DEMO/"report.json").read_bytes())


def test_indications_and_checked_coverage():
    c=medical_v2.coverage(CAT,LIB)
    assert len(c["regular"])==37 and len(c["experimental"])==6
    assert len(medical_v2.scenarios())==48
    with pytest.raises(ValueError):
        medical_v2.match("Kardiologie",["1227"])
    assert medical_v2.match("Kardiologie",["651","651"])["repeat"]


def test_replay_demo_and_all_layouts(tmp_path):
    p=json.loads((DEMO/"replay.json").read_bytes())
    s=p["studio_settings"]
    report=run_training_dataset(count=10,sampling="legacy",seed=s["seed"],period_start=date.fromisoformat(s["start"]),
        period_end=date.fromisoformat(s["end"]),quotas=s["quotas"],document_layouts=s["layouts"],
        output_root=tmp_path,catalog=CAT,library=LIB,plan=benchmark.offline_training_plan(
            benchmark.training_offerings(CAT,LIB),s["max_visits"]))
    assert report["invoices"]==REPORT["invoices"]
    assert len(report["coverage"]["layouts"])==6
    assert not audit_batch(DEMO,REPORT,CAT)["errors"]
    assert all(r["diagnosis"]!="Ambulante Diagnostik" for r in report["invoices"])


@pytest.mark.parametrize("index",range(12))
def test_independent_constraints(index):
    r=benchmark.trial(index,42,None,CAT,LIB)
    assert r["fulfilled"] and r["calls"]==0


def test_invalid_planner():
    class Fake:
        calls=0
        tokens=[]
        def __call__(self,*args):
            self.calls+=1
            return {"pools":[]}
    r=benchmark.trial(0,42,"test",CAT,LIB,Fake())
    assert r["repairs"]==2 and not r["valid"] and not r["fulfilled"]


@pytest.mark.skipif(not shutil.which("pdftoppm"),reason="Poppler optional")
def test_image_pdf(tmp_path):
    row=REPORT["invoices"][1]
    raw=(DEMO/"pairs"/row["files"]["pdf"]).read_bytes()
    blob,meta=degrade(raw,"Scan",3)
    assert not any(p.extract_text() for p in PdfReader(BytesIO(blob)).pages)
    assert (blob,meta)==degrade(raw,"Scan",3)
    options=dict(count=1,period_start=date(2025,1,1),period_end=date(2025,2,1),catalog=CAT,library=LIB,seed=5,output_root=tmp_path)
    a=run_training_dataset(**options,quality_mode="Scan")
    b=run_training_dataset(**options)
    assert a["invoices"][0]["sha256"]==b["invoices"][0]["sha256"]
    assert (Path(a["run_dir"])/"variants.zip").exists()


def test_extraction_metrics_and_failed_prediction(tmp_path):
    rows=REPORT["invoices"]
    attempts=[batch_extract.step(DEMO,r,tmp_path/f"{i}.json") for i,r in enumerate(rows)]
    assert batch_extract.score(DEMO,rows,attempts)["exact"]==1
    attempts[0]["prediction"]["line_items"].pop()
    attempts[1]["prediction"]["line_items"]*=2
    calls=[]
    def broken(messages,schema):
        calls.append(messages)
        return {}
    attempts[2]=batch_extract.step(DEMO,rows[2],tmp_path/"broken.json",broken)
    score=batch_extract.score(DEMO,rows,attempts)
    assert len(calls)==2 and score["success"]==9 and score["counts"]["extra"]>0
    assert score["counts"]["missing"]==1 and score["exact"]<1
    assert "line_items" not in calls[0][1]["content"]


def test_age_and_specialty_violation():
    row=REPORT["invoices"][0]
    invoice=Invoice.model_validate_json((DEMO/"pairs"/row["files"]["json"]).read_bytes())
    invoice.patient.birth_date=invoice.issue_date
    invoice.provider.specialty="HNO"
    assert {"A01","S01"}<={r["rule"] for r in medical_v2.findings(invoice,row)}


def test_groups_are_disjoint():
    rows=[(str(i),[],(i%31,),["letter","practice","statement"][i%3],False,i) for i in range(60)]
    for mode in ("A","B"):
        train,test=split(rows,mode)
        assert train and test
        for j in (0,2,5):
            assert not {r[j] for r in train}&{r[j] for r in test}


def test_demo_and_research_tabs():
    a=AppTest.from_file(str(ROOT/"app.py"),default_timeout=45).run()
    def click(label):
        next(b for b in a.button if b.label==label).click().run()
        assert not a.error and not a.exception
    click("Beispiel ausprobieren")
    click("Generierungsplan erstellen")
    assert a.session_state["proposal"][0]["count"]==10
    a.get("segmented_control")[0].set_value("Qualität & Evaluation").run()
    assert a.metric[0].value=="10" and not a.exception
    a.get("segmented_control")[1].set_value("Modellevaluation").run()
    a.selectbox[1].select("Gespeichertes Beispiel").run()
    assert a.metric[0].value=="10 / 10" and not a.exception
    a.radio[0].set_value("Qwen2.5:3B · 5 PDF").run()
    assert a.metric[0].value=="1 / 5" and not a.exception
    a.selectbox[1].select("Trainingsexperiment").run()
    assert not a.exception and not a.error


def test_summary_and_saved_comparison():
    from io import BytesIO
    from ui.research import summary_pdf
    pdf=PdfReader(BytesIO(summary_pdf({"Validierungsquote":.75,"Abgelehnt":None})))
    assert "75,0%" in pdf.pages[0].extract_text() and "keine Messung" in pdf.pages[0].extract_text()
    results=json.loads((DEMO/"benchmark.json").read_bytes())
    for method in ("Regelbasiert","KI-gestützt"):
        assert [r["request"] for r in results if r["method"]==method]==[c[0] for c in benchmark.CASES]
