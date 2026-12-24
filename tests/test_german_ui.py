from pathlib import Path
import json

import pytest
from streamlit.testing.v1 import AppTest
from invoice_gen import request_ui, training
from invoice_gen.case_profiles import read_plan
from invoice_gen.catalog import load_catalog
from invoice_gen.scenarios import load_scenarios
from invoice_gen.request_planner import capabilities
from invoice_gen.studio import distribute, requirements

ROOT = Path(__file__).resolve().parents[1]
REG = capabilities(load_catalog(ROOT/"data/service_catalog.json"),load_scenarios(ROOT/"data/demo_scenarios.json"))


def test_german_description():
    parsed = requirements("Erstelle 3.000 medizinische Rechnungen aus den Bereichen Kardiologie, Pneumologie und Augenheilkunde. Berücksichtige Erstuntersuchungen, Kontrolltermine, wiederholte diagnostische Leistungen und komplexe Behandlungsverläufe.",REG)
    assert parsed["count"]==3000 and parsed["minimum"]==2
    assert parsed["repeat"] and parsed["complex"] and not parsed["issues"]
    assert parsed["areas"]==["Kardiologie","Pneumologie","Augenheilkunde"]
    parsed = requirements("10 Rechnungen, 4 Kardiologie und 6 HNO, zwei bis drei Besuche",REG)
    assert parsed["quotas"]=={"Kardiologie":4,"Hals-Nasen-Ohrenheilkunde":6}
    assert (parsed["minimum"],parsed["maximum"])==(2,3)


@pytest.mark.parametrize("text",["Dermatologie","MRT","Orthopädie","Kardiologie GOÄ 999999",
    "Kardiologie GOÄ 651 und 999999","50% HNO","1 Besuch mit Wiederholungen","0 Besuche","3 Rechnungen, 2 HNO und 2 Pneumologie"])
def test_conflicts(text):
    assert requirements(text,REG)["issues"]


def test_exact_distribution():
    assert distribute(10,["a","b","c"])=={"a":4,"b":3,"c":3}
    for values in ({"a":1,"b":2},{"a":0,"b":4},{"a":4}):
        with pytest.raises(ValueError):
            distribute(4,["a","b"],values)


def click(app,name):
    next(b for b in app.button if b.label==name).click().run()
    assert not app.exception and not app.error


def studio(tmp_path,monkeypatch):
    original=training.run_training_dataset
    def run(**options):
        options["output_root"]=tmp_path
        return original(**options)
    monkeypatch.setattr(training,"run_training_dataset",run)
    app=AppTest.from_file(str(ROOT/"app.py"),default_timeout=45).run()
    click(app,"Neuen Datensatz erstellen")
    return app


def test_selection_complex_export(tmp_path,monkeypatch):
    app=studio(tmp_path,monkeypatch)
    click(app,"Auswahl zurücksetzen")
    assert app.multiselect[0].value==[]
    click(app,"Alle Fachrichtungen auswählen")
    assert len(app.multiselect[0].value)==4
    app.multiselect[0].set_value(["Augenheilkunde"]).run()
    app.number_input[0].set_value(3).run()
    next(w for w in app.selectbox if w.label=="Komplexität der Behandlungsfälle").select("Fallprofile mit Eingriffen").run()
    click(app,"Generierungsplan erstellen")
    click(app,"Datensatz generieren")
    folder=next(tmp_path.glob("training-*"))
    report=json.loads((folder/"report.json").read_bytes())
    assert report["complex_pathway_invoices"]==3 and not report["quality"]["errors"]
    assert read_plan((folder/"plan.json").read_text()).case_ids
    click(app,"Ergebnisse analysieren")
    for option in ("Rechnungen","Validierung","Downloads"):
        app.radio[0].set_value(option).run()
        assert not app.exception and not app.error
    assert len(app.get("download_button"))>=4


def test_live_plan_reused_with_test_provider(tmp_path,monkeypatch):
    calls=[]
    def select(messages,schema):
        calls.append(messages)
        return {"plans":[dict(area="Kardiologie",description="Ruhe-EKG",first_consultation=False,
                    visits=[dict(day=0,services=[dict(code="651",quantity=1,factor="1.0")])])]}
    monkeypatch.setattr(request_ui,"provider_settings",lambda:("Test","Modell","Version",select))
    app=studio(tmp_path,monkeypatch)
    app.radio[0].set_value("KI-gestützte Generierung").run()
    app.text_area[0].set_value("Eine Rechnung Kardiologie mit einem Besuch und GOÄ 651").run()
    assert next(b for b in app.button if b.label=="Generierungsplan erstellen").disabled
    click(app,"Angaben übernehmen")
    click(app,"Generierungsplan erstellen")
    click(app,"Datensatz generieren")
    assert len(calls)==1


def test_offline_ollama(tmp_path,monkeypatch):
    monkeypatch.setattr(request_ui,"installed_models",lambda:{})
    app=studio(tmp_path,monkeypatch)
    app.radio[0].set_value("KI-gestützte Generierung").run()
    assert any("Ollama" in msg.value for msg in app.warning)
    assert next(b for b in app.button if b.label=="Generierungsplan erstellen").disabled
