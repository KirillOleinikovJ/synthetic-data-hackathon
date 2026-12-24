import json
from datetime import date
from pathlib import Path

import pytest

from invoice_gen import request_planner as rp
from invoice_gen.batch_review import audit_batch
from invoice_gen.case_profiles import read_plan
from invoice_gen.catalog import load_catalog
from invoice_gen.llm_client import LLMUnavailable
from invoice_gen.scenarios import load_scenarios
from invoice_gen.training import run_training_dataset

ROOT = Path(__file__).resolve().parents[1]
CAT = load_catalog(ROOT/"data/service_catalog.json")
LIB = load_scenarios(ROOT/"data/demo_scenarios.json")
REG = rp.capabilities(CAT,LIB)
REQUEST = "Создай 5 счетов: 1 по кардиологии, 1 по пульмонологии, 1 по ЛОР, 1 по офтальмологии и 1 по неврологии. От одного до трёх визитов."


def recipe(text=REQUEST,mode="experimental"):
    return rp.Recipe(request=text,brief=rp.interpret(text,None,REG),start=date(2026,1,1),end=date(2026,1,31),
                     mode=mode,seed=18,provider="mock",model="test",model_revision="fixture",rules=rp.rule_versions())


def responder(messages,schema):
    ctx = json.loads(messages[-1]["content"])
    assert "AreaPlan" in schema.model_json_schema()["$defs"]
    area = ctx["area"]
    assert set(ctx["codes"]) == set(REG[area]["codes"])
    return {"plans":[{"area":area,"description":"Synthetische Untersuchung","first_consultation":False,
                      "visits":[{"day":0,"services":[{"code":next(iter(ctx["codes"])),"quantity":1,"factor":"1.0"}]}]}
                     for _ in range(ctx["number_of_plans"])]}


def test_literal_quota_and_visits():
    r=recipe()
    assert r.brief.total==5 and len(r.brief.allocations)==5
    assert (r.brief.min_visits,r.brief.max_visits)==(1,3)
    with pytest.raises(ValueError,match="Сумма"):
        recipe(REQUEST.replace("5 счетов","6 счетов"))
    with pytest.raises(ValueError,match="несколько раз"):
        recipe("2 счета: 1 по кардиологии и 1 по Kardiologie.")
    with pytest.raises(ValueError,match="Минимум"):
        recipe(REQUEST.replace("одного до трёх","5 до 2"))


def test_free_text_interpretation_and_ambiguity():
    form = lambda *_: {"brief":{"total":3,"allocations":[{"area":"ENT","count":3}],"min_visits":1,"max_visits":2},
                       "clarification":""}
    brief = rp.interpret("Предложи подходящую область для трёх документов.",form,REG)
    assert brief.allocations[0].area=="Hals-Nasen-Ohrenheilkunde"
    with pytest.raises(ValueError,match="Уточните"):
        rp.interpret("Около половины по кардиологии",lambda *_:{"brief":None,"clarification":"Уточните количество"},REG)


def test_support_tracks_capabilities():
    assert rp.support("cardiology",REG)["status"]=="supported"
    assert rp.support("неврология",REG)["status"]=="partial"
    assert rp.support("нефрология",REG)["codes"]=={}
    unknown=rp.support("Неизвестная область",REG)
    assert unknown["status"]=="unsupported" and "Kardiologie" in unknown["alternatives"]
    with pytest.raises(ValueError,match="Neurologie"):
        rp.check_settings(recipe(mode="verified"),REG)
    with pytest.raises(ValueError):
        rp.check_settings(recipe("1 счёт: 1 по неизвестной."),REG)


def test_group_retry_and_invalid_combinations():
    r=recipe("2 счета: 2 по кардиологии.","verified")
    attempts=[]
    def select(messages,schema):
        response=responder(messages,schema)
        attempts.append(messages[-1]["content"])
        if len(attempts)==1:
            response["plans"][0]["visits"][0]["services"][0]["code"]="99999"
        return response
    plans=rp.propose(r,"Kardiologie",2,select,CAT,REG)
    assert len(plans)==2 and len(attempts)==2 and "validation_error" in attempts[-1]
    plans[0].visits[0].services.append(plans[0].visits[0].services[0])
    with pytest.raises(ValueError,match="combination"):
        rp.compile_one(plans[0],"Kardiologie",r,CAT,REG)
    with pytest.raises(ValueError,match="трёх попыток"):
        rp.propose(r,"Kardiologie",2,lambda *_: {"plans":[]},CAT,REG)


def test_five_area_generation_and_replay(tmp_path):
    r=recipe()
    for a in r.brief.allocations:
        r.plans.extend(rp.propose(r,a.area,1,responder,rp.experimental_catalog(CAT),REG))
    def export(plan):
        return run_training_dataset(count=99,seed=999,period_start=date.today(),period_end=date.today(),
                                    catalog=CAT,library=LIB,output_root=tmp_path,plan=plan)
    report=export(r)
    folder=Path(report["run_dir"])
    assert report["count"]==5 and report["coverage"]["specialties"]=={a.area:1 for a in r.brief.allocations}
    assert not audit_batch(folder,report,CAT)["errors"] and report["quality"]["warnings"]
    for row in report["invoices"]:
        assert "EXPERIMENTELL" in json.loads((folder/"pairs"/row["files"]["json"]).read_bytes())["notes"]
    saved=read_plan((folder/"plan.json").read_bytes())
    second=export(saved)
    assert (Path(second["run_dir"])/"invoices.zip").read_bytes()==(folder/"invoices.zip").read_bytes()
    saved.plans.pop()
    with pytest.raises(ValueError,match="квотам"):
        export(saved)


def test_no_local_provider(monkeypatch):
    def offline(*args,**kwargs):
        raise LLMUnavailable("offline")
    monkeypatch.setattr(rp,"_request_json",offline)
    with pytest.raises(LLMUnavailable):
        rp.installed_models()
    with pytest.raises(ValueError,match="запустите модель"):
        rp.interpret("Предложи пять областей",None,REG)



def test_ui_preview_refine_confirm_and_download(tmp_path,monkeypatch):
    from streamlit.testing.v1 import AppTest
    from invoice_gen import request_ui
    from invoice_gen.training import run_training_dataset as generate

    monkeypatch.setattr(request_ui,"installed_models",lambda:{"qwen2.5:3b":"local-test-digest"})
    monkeypatch.setattr(request_ui,"training_planner_from_env",lambda **kwargs:(responder,"qwen2.5:3b"))
    monkeypatch.setattr(request_ui.training,"run_training_dataset",lambda **kwargs:generate(**{**kwargs,"output_root":tmp_path}))
    app = AppTest.from_file(str(ROOT/"app.py"),default_timeout=45).run()
    next(b for b in app.button if b.label=="Neuen Datensatz erstellen").click().run()
    app.radio[0].set_value("KI-gestützte Generierung").run()
    app.text_area[0].set_value("Erstelle 6 Rechnungen mit 3 Kardiologie und 3 HNO. 1 bis 2 Besuche.").run()
    def click(label):
        next(b for b in app.button if b.label==label).click().run()
        assert not app.exception and not app.error
    click("Angaben übernehmen")
    next(w for w in app.radio if w.label=="Downloadformat").set_value("pdf").run()
    click("Generierungsplan erstellen")
    original=[p.model_dump() for p in app.session_state["proposal"][0]["plan"].plans if p.area!="Kardiologie"]
    click("Nur diese Fachrichtung neu planen")
    recipe=app.session_state["proposal"][0]["plan"]
    assert original==[p.model_dump() for p in recipe.plans if p.area!="Kardiologie"]
    calls=len(recipe.history)
    click("Datensatz generieren")
    assert len(app.session_state["proposal"][0]["plan"].history)==calls
    folder=Path(app.session_state["created"])
    report=json.loads((folder/"report.json").read_bytes())
    assert report["count"]==6 and report["quality"]["errors"]==[]
    assert (folder/"pdf-only.zip").exists()
