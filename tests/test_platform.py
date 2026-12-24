import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from zipfile import ZipFile

import pytest
from streamlit.testing.v1 import AppTest

from usecases.spec import UseCaseSpec,Plan,Column,car,claims,rental,save,saved
from usecases.engine import generate,validate
from usecases.designer import example_fields,configure,propose,quantity
from usecases.store import run,sample
from invoice_gen.studio import requirements

ROOT=Path(__file__).resolve().parents[1]


def plan(factory=car,count=5):
    spec=factory()
    spec.confirmed=True
    return Plan(spec=spec,count=count,seed=10,start=date(2025,1,1),end=date(2025,12,31))


def test_unconfirmed_invalid_and_operators(tmp_path):
    with pytest.raises(ValueError):
        save(tmp_path,car())
    for change in ({"version":2},{"tax_percent":101},{"fields":[{"label":"A","kind":"exec"}]},
                   {"fields":[{"label":"A","kind":"Anteil","source":"A"}]},
                   {"layouts":["../a"]},{"formats":[]},{"name":"../sensitive"}):
        with pytest.raises(ValueError):
            UseCaseSpec.model_validate({**car().model_dump(),**change})


def test_storage_and_calculations(tmp_path):
    p=plan()
    path=save(tmp_path,p.spec)
    assert list(saved(tmp_path))==[p.spec]
    assert path.parent==tmp_path/"specs"
    preview=list(sample(p))
    folder=run(p,tmp_path)
    repeated=Plan.model_validate_json((folder/"plan.json").read_bytes())
    assert preview==list(sample(repeated))
    with ZipFile(folder/"dataset.zip") as archive:
        for i,(row,pdf) in enumerate(preview,1):
            stem="pairs/"+row["id"]
            assert archive.read(stem+".pdf")==pdf
            assert json.loads(archive.read(stem+".json"))==row
            assert json.loads(archive.read(stem+".positions.json"))["fields"]["id"]["page"]==1
            net=sum(Decimal(x["unit"])*x["quantity"] for x in row["items"])
            assert Decimal(row["totals"]["gross"])==net+Decimal(row["totals"]["vat"])
            row["totals"]["vat"]="0.00"
            with pytest.raises(ValueError):
                validate(p,row,i)


def test_claims_relationships_and_export(tmp_path):
    p=plan(claims,100)
    folder=run(p,tmp_path)
    assert len((folder/"data.csv").read_text(encoding="utf-8-sig").splitlines())==101
    for i in range(1,101):
        r=generate(p,i)
        assert ("Bewilligt" in r)==(r["Status"]=="Reguliert")
        assert Decimal(r.get("Bewilligt","0"))<=Decimal(r["Forderung"])
    report=json.loads((folder/"report.json").read_bytes())
    assert report["checks"]["PDF-Text und Referenz"] is None
    assert report["duplicates"]==98


def test_generic_operators_and_optional():
    p=plan(rental)
    p.spec.fields.extend([Column(label="Wert",kind="Betrag",low=3,high=3),
                          Column(label="Anzahl",kind="Ganzzahl",low=2,high=2),
                          Column(label="Gesamt",kind="Produkt",source="Wert",second="Anzahl"),
                          Column(label="Zusatz",kind="Name",chance=30)])
    p=Plan.model_validate_json(p.model_dump_json())
    rows=[generate(p,i) for i in range(1,20)]
    assert {r["Gesamt"] for r in rows}=={"6.00"}
    assert {("Zusatz" in r) for r in rows}=={True,False}


def test_failure_never_publishes(tmp_path,monkeypatch):
    from usecases import store
    def fail(spec,row):
        if row["id"].endswith("3"):
            raise ValueError("Fehler")
        return original(spec,row)
    original=store.render
    monkeypatch.setattr(store,"render",fail)
    with pytest.raises(ValueError):
        run(plan(),tmp_path)
    assert not list(tmp_path.iterdir())


def test_designer_and_correction():
    calls=[]
    def select(messages,schema):
        calls.append(messages)
        if len(calls)==1:
            return {"invalid":True}
        return dict(spec=plan().spec.model_dump(),ambiguities=["Steuer prüfen"])
    spec,notes,n=propose("Auto","Create car repair invoices","",select)
    assert n==2 and notes and not spec.confirmed and spec.origin=="KI-Vorschlag"
    assert "correction" in calls[-1][-1]["content"]
    assert quantity("Create 200 German car repair invoices")==200
    assert configure(spec,"7 % VAT").tax_percent==7
    with pytest.raises(ValueError,match="GOÄ"):
        configure(spec,"medical invoices")
    with pytest.raises(ValueError,match="dreimal"):
        propose("Test","table","",lambda *_:{})


def test_reference_privacy():
    for name,data in [("a.csv",b"Name;Amount\nSECRET;3"),("a.json",b'[{"Name":"SECRET","Amount":3}]')]:
        cols=example_fields(name,data)
        assert [f.kind for f in cols]==["Name","Betrag"]
        assert "SECRET" not in repr(cols)
    for name,data in [("a.pdf",b"invalid"),("a.jpg",b"jpeg"),("a.csv",b"a"*2000001)]:
        with pytest.raises(ValueError):
            example_fields(name,data)


def test_medical_description():
    registry={a:{"codes":{"1":"Test"}} for a in ["Kardiologie","Pneumologie","Augenheilkunde"]}
    info=requirements("Erstelle 100 Rechnungen: 40 Kardiologie, 35 Pneumologie und 25 Augenheilkunde. Einige Patienten sollen mehrere Behandlungstermine haben.",registry)
    assert not info["issues"] and list(info["quotas"].values())==[40,35,25] and info["mixed"] and info["minimum"]==1
    info=requirements("Generate 200 medical invoices for cardiology patients with consultations, ECG examinations and follow-up visits.",registry)
    assert info["areas"]==["Kardiologie"] and info["count"]==200 and info["minimum"]==2


def test_ui_flow(tmp_path,monkeypatch):
    from ui import designer
    monkeypatch.setattr(designer,"run",lambda plan,root,*args:run(plan,tmp_path,*args))
    monkeypatch.setattr(designer,"save",lambda root,spec:save(tmp_path,spec))
    a=AppTest.from_file(str(ROOT/"app.py"),default_timeout=45).run()
    def click(label):
        next(b for b in a.button if b.label==label).click().run()
        assert not a.error and not a.exception
    click("Versicherungsschäden")
    click("Entwurf erstellen")
    a.checkbox[-1].check().run()
    click("Vorlage lokal speichern")
    click("Vorschau erstellen")
    assert a.session_state["proof"]
    a.number_input[0].set_value(7).run()
    assert "proof" not in a.session_state
    click("Entwurf erstellen")
    a.checkbox[-1].check().run()
    click("Vorschau erstellen")
    click("Datensatz generieren")
    a.run()
    assert len(list(tmp_path.glob("documents-*")))==1
    assert list(saved(tmp_path))


def test_generic_external_extraction(tmp_path):
    from usecases.evaluate import evaluate
    p=plan(car,2)
    folder=run(p,tmp_path)
    rows=[generate(p,i) for i in [1,2]]
    assert evaluate(folder,p,rows)["lines"]==1
    rows[0]["items"].append(rows[0]["items"][0])
    rows[1]["items"].pop()
    rows[0]["items"][0]["unit"]="1.00"
    score=evaluate(folder,p,rows)
    assert score["extra"]==score["missing"]==score["wrong"]==1
    assert score["documents"]==0 and score["f1"]<1


def test_compact_structured_model():
    spec,_,n=propose("Lieferliste","Delivery table","",lambda *_:dict(document_type="Tabelle",
        fields=[dict(label="Lieferdatum",kind="Datum",parameters="{}")],
        tax_percent=0,labor=[],parts=[],formats=["CSV","JSON"],ambiguities=[]),compact=True)
    assert n==1 and not spec.confirmed and spec.fields[0].kind=="Datum"


def test_text_pdf_and_multipage():
    from fpdf import FPDF
    from io import BytesIO
    from pypdf import PdfReader
    pdf=FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica",size=12)
    pdf.text(20,30,"Betrag: 50")
    assert example_fields("beispiel.pdf",bytes(pdf.output()))[0].kind=="Betrag"
    p=plan(car)
    p.spec.max_items=80
    assert any(len(PdfReader(BytesIO(blob)).pages)>1 for row,blob in sample(p))


def test_ai_visit_families_once(tmp_path,monkeypatch):
    from invoice_gen import request_ui,training
    calls=[]
    def planner(messages,schema):
        calls.append(messages)
        return dict(pools=[dict(specialty="Kardiologie",consultation=True,
                            visits=[{"codes":["650","651"]},{"codes":["651","652"]}])])
    monkeypatch.setattr(request_ui,"provider_settings",lambda:("Test","Modell","Version",planner))
    original=training.run_training_dataset
    monkeypatch.setattr(training,"run_training_dataset",lambda **opts:original(**{**opts,"output_root":tmp_path}))
    a=AppTest.from_file(str(ROOT/"app.py"),default_timeout=45).run()
    def click(label):
        next(b for b in a.button if b.label==label).click().run()
        assert not a.error and not a.exception
    click("Medizinische Rechnungen")
    a.radio[0].set_value("KI-gestützte Generierung").run()
    a.text_area[0].set_value("Erstelle 40 Rechnungen Kardiologie mit 2 Besuchen").run()
    click("Angaben übernehmen")
    check=next(c for c in a.checkbox if "Wiederverwendbare" in c.label)
    if not check.value:
        check.check().run()
    click("Generierungsplan erstellen")
    pdf,ref=a.session_state["med_sample"][0]
    click("Datensatz generieren")
    folder=Path(a.session_state["created"])
    assert len(calls)==1
    assert json.loads((folder/"pairs"/(ref["invoice_number"]+".json")).read_bytes())==ref
    assert (folder/"pairs"/(ref["invoice_number"]+".pdf")).read_bytes()==pdf
