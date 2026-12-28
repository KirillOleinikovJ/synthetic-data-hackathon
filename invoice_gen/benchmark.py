"""Matched planning experiment with a shared, deterministic intake."""
import argparse
import json
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from uuid import uuid4

from .catalog import load_catalog
from .scenarios import load_scenarios
from .studio import requirements, distribute
from .training import run_training_dataset,training_offerings
from .training_plan import offline_training_plan,request_training_plan,_ollama_training_planner
from .llm_client import LLMUnavailable
from .request_planner import capabilities,installed_models

K,P,A,H="Kardiologie","Pneumologie","Augenheilkunde","Hals-Nasen-Ohrenheilkunde"
# Expectations are not passed to either planner.
CASES=[
 ("5 Rechnungen Kardiologie mit 1 Besuch",{K:5},1,1),
 ("6 Rechnungen Pneumologie mit 2 Besuchen",{P:6},2,2),
 ("8 Rechnungen HNO und Augenheilkunde",{H:4,A:4},1,5),
 ("10 Rechnungen: 6 Kardiologie und 4 Pneumologie",{K:6,P:4},1,5),
 ("8 einfache Rechnungen HNO im Layout Praxisrechnung",{H:8},1,1,"practice"),
 ("6 Rechnungen Augenheilkunde mit 3 bis 4 Besuchen",{A:6},3,4),
 ("5 Rechnungen Kardiologie vom 2025-01-01 bis 2025-01-31",{K:5},1,5,None,["2025-01-01","2025-01-31"]),
 ("10 Rechnungen Dermatologie",None),
 ("Etwa 20 Rechnungen Kardiologie",None),
 ("12 Rechnungen: 5 Kardiologie und 7 HNO mit 2 Besuchen im Layout Kurzrechnung",{K:5,H:7},2,2,"compact"),
 ("6 komplexe Rechnungen Pneumologie",{P:6},2,5),
 ("12 Rechnungen: 2 Kardiologie und 3 Pneumologie",None)]
ROOT=Path(__file__).resolve().parents[1]


def trial(index,seed,model,catalog,library,select=None):
    text,expected,*constraints=CASES[index]
    result=dict(request=text,seed=seed,method="KI-gestützt" if select else "Regelbasiert",model=model if select else None,
                calls=0,tokens=None,cost=None,repairs=0,valid=False,generated=False,fulfilled=False,render_s=None)
    start=perf_counter()
    try:
        info=requirements(text,capabilities(catalog,library))
        if info["issues"] or not info["areas"] or not info["count"]:
            result.update(status="Eingabe abgelehnt",fulfilled=expected is None)
            return result
        quotas=distribute(info["count"],info["areas"],info["quotas"] or None)
        low,high=info["minimum"],info["maximum"] or 5
        offerings=training_offerings(catalog,library)
        eligible={k:offerings[k] for k in quotas}
        if select:
            plan,_=request_training_plan(select,text,eligible,info["count"],high,low,True)
        else:
            plan=offline_training_plan(eligible,high)
            plan.pools=[p for p in plan.pools if len(p.visits)>=low]
        result.update(valid=True,plan=plan.model_dump(),planning_s=round(perf_counter()-start,3))
        dates=info["dates"] or ["2025-01-01","2025-02-01"]
        t=perf_counter()
        with TemporaryDirectory() as tmp:
            report=run_training_dataset(count=info["count"],period_start=date.fromisoformat(dates[0]),
                period_end=date.fromisoformat(dates[1]),catalog=catalog,library=library,seed=seed,plan=plan,
                quotas=quotas,max_visits=high,document_layouts=info["layouts"] or None,output_root=Path(tmp))
            result["render_s"]=round(perf_counter()-t,3)
            from .analytics import records
            result.update(issue_dates=len({d["issue_date"] for _,d in records(Path(report["run_dir"]))}),
                          checked=report["quality"]["checked"],per_second=round(report["count"]/max(.001,result["render_s"]),2),
                          eligible_codes=len(report["eligible"]["codes"]),strategy=report["sampling"]["strategy"])
        c=report["coverage"]
        checks={"Mengen":c["specialties"]==expected,"Besuche":all(constraints[0]<=int(n)<=constraints[1] for n in c["visits"])}
        if len(constraints)>2 and constraints[2]:
            checks["Layout"]=set(c["layouts"])=={constraints[2]}
        if len(constraints)>3:
            checks["Zeitraum"]=[report["period_start"],report["period_end"]]==constraints[3]
        result.update(status="Erzeugt",generated=True,fulfilled=all(checks.values()),checks=checks,
            scenarios=len(c["cases"]),combinations=c["unique_compositions_ignoring_visit_order"],
            structures=c["unique_structures"],codes=len(c["billed_codes"]),documents=report["count"])
    except (ValueError,KeyError,LLMUnavailable,TimeoutError) as exc:
        result.update(status="Anbieterfehler" if isinstance(exc,LLMUnavailable) else "Prüfung fehlgeschlagen")
    finally:
        result.setdefault("planning_s",round(perf_counter()-start,3))
        if select:
            calls=select.calls
            result.update(calls=calls,repairs=max(0,calls-1),tokens=sum(select.tokens) if calls and len(select.tokens)==calls else None)
    return result


def compare(indices,seeds,model,root,progress=None):
    models=installed_models()
    if model not in models:
        raise LLMUnavailable("Ollama")
    c=load_catalog(ROOT/"data/service_catalog.json")
    lib=load_scenarios(ROOT/"data/demo_scenarios.json")
    rows=[]
    root.mkdir(exist_ok=True,parents=True)
    file=root/f"vergleich-{uuid4().hex[:10]}.json"
    for seed in seeds:
        for i in indices:
            for ai in (False,True):
                select=_ollama_training_planner(model,seed)[0] if ai else None
                row=trial(i,seed,model,c,lib,select)
                rows.append(dict(row,revision=models[model] if ai else None))
                file.with_suffix(".tmp").write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding="utf-8")
                file.with_suffix(".tmp").replace(file)
                if progress:
                    progress(len(rows)/(2*len(indices)*len(seeds)))
    return file


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--model",default="qwen2.5:3b")
    p.add_argument("--cases",type=int,nargs="+",default=[1])
    p.add_argument("--seeds",type=int,nargs="+",default=[42])
    args=p.parse_args()
    print(compare([n-1 for n in args.cases],args.seeds,args.model,ROOT/"output/experiments"))
