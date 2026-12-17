"""German plan review and confirmation for both generation modes."""
import json
import os
from datetime import date, timedelta
from time import perf_counter

import streamlit as st
from invoice_gen import training
from invoice_gen.case_profiles import case_profiles, read_plan, choose_cases
from invoice_gen.llm_client import LLMUnavailable, client_from_env
from invoice_gen.request_planner import (
    Recipe, Brief, Allocation, capabilities, installed_models, experimental_catalog,
    rule_versions, propose, interpret,
)
from invoice_gen.studio import distribute, preview, requirements, verify_intent
from invoice_gen.training_plan import training_planner_from_env, gemini_training_planner, offline_training_plan

from ui.labels import LAYOUTS


def provider_settings():
    choices = ["Lokales KI-Modell (Ollama)","Google Gemini"]
    if os.getenv("OPENAI_API_KEY") and os.getenv("OPENAI_MODEL"):
        choices.append("OpenAI-kompatible API")
    provider = st.selectbox("KI-Anbieter",choices)
    if provider == choices[0]:
        try:
            models = installed_models()
        except (LLMUnavailable,ValueError,KeyError):
            models = {}
        if not models:
            st.warning("Kein lokales Modell erreichbar. Ollama starten, „ollama pull qwen2.5:3b“ ausführen und die Seite aktualisieren.")
            return provider,"","",None
        model = st.selectbox("KI-Modell",sorted(models))
        st.caption("Ollama verbunden · lokale Verarbeitung")
        return provider,model,models[model],training_planner_from_env(local_model=model)[0]
    st.caption("Der externe Anbieter erhält die Beschreibung und passende Katalogeinträge. Es können Kosten entstehen.")
    if provider=="Google Gemini":
        key = st.session_state.get("gemini_key") or os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
        if not key:
            st.warning("Bitte den Gemini-Schlüssel unter Einstellungen hinterlegen.")
            return provider,"","",None
        select,model = gemini_training_planner(key)
    else:
        client = client_from_env()
        select,model = client.select_structured,client.model
    st.write("Modell · "+model)
    return provider,model,model,select


def apply_description(info):
    st.session_state.areas = info["areas"]
    if info["count"] and 1<=info["count"]<=10000:
        st.session_state.total = info["count"]
    if info["maximum"]:
        st.session_state.maximum = info["maximum"]
    st.session_state.split = "Individuelle Verteilung" if info["quotas"] else "Gleichmäßig verteilen"
    for area,value in info["quotas"].items():
        st.session_state["amount_"+area]=value


def build_ai(recipe,select,catalog,registry,only=None):
    effective = experimental_catalog(catalog) if recipe.mode=="experimental" else catalog
    result = recipe.model_copy(deep=True)
    if only:
        result.plans = [p for p in result.plans if p.area!=only]
    bar = st.progress(0)
    try:
        for a in result.brief.allocations:
            if only and a.area!=only:
                continue
            remaining = a.count
            while remaining:
                bar.progress(len(result.plans)/result.brief.total,text=f"Generierungsplan wird erstellt … {a.area} · {a.count-remaining}/{a.count}")
                group = propose(result,a.area,min(3,remaining),select,effective,registry)
                result.plans.extend(group)
                remaining -= len(group)
        verify_intent(requirements(result.request,registry),result)
        return result
    finally:
        bar.empty()


def invalidate(key):
    if st.session_state.get("signature")!=key:
        st.session_state.signature=key
        st.session_state.pop("proposal",None)
        st.session_state.pop("created",None)


def create(catalog,library,root):
    registry = capabilities(catalog,library)
    pools = training.training_offerings(catalog,library)
    profiles = case_profiles(catalog,library,pools)
    st.subheader("Datensatz beschreiben")
    mode = st.radio("Generierungsmodus",["Regelbasierte Generierung","KI-gestützte Generierung"],horizontal=True)
    ai = mode.startswith("KI")
    provider,model,rev,select = provider_settings() if ai else ("Regelbasiert","","",None)
    text = ""
    if ai:
        text = st.text_area("Beschreibung des gewünschten Datensatzes",height=110,max_chars=10000,
            placeholder="Erstelle 30 Rechnungen aus Kardiologie und Pneumologie mit 2 bis 3 Besuchen und wiederholten Leistungen.")
    experimental = ai and st.checkbox("Experimentelle Fachrichtungen zulassen",help="Neurologie und Gastroenterologie mit eingeschränkter Tarifprüfung.")
    allowed = [a for a,v in registry.items() if v["codes"] and (experimental or a in pools)]
    info = requirements(text,registry)
    if ai and text:
        st.caption("Geprüft werden erkannte Fachrichtungen, Mengen, Besuche und GOÄ-Ziffern. Weitere Freitextwünsche bitte im Plan prüfen.")
        with st.expander("Verfügbare Leistungen anzeigen"):
            st.dataframe([{"Fachrichtung":a,"GOÄ-Ziffer":code,"Leistung":label}
                          for a in allowed for code,label in registry[a]["codes"].items()],hide_index=True)
        if set(info["areas"])-set(allowed):
            st.warning("Die gewünschte Fachrichtung ist nur experimentell verfügbar. Bitte den Modus prüfen.")
        elif not info["issues"]:
            st.caption("Erkannt · "+" · ".join([str(info["count"] or "Anzahl offen"),*info["areas"],
                        *[label for k,label in [("repeat","Wiederholungen"),("complex","Kontrollverlauf"),("diverse","Vielfalt")] if info[k]]]))
            if info["areas"]:
                st.button("Angaben übernehmen",on_click=apply_description,args=(info,))
            elif select and st.button("Fachrichtungen mit KI vorschlagen"):
                brief = interpret(text,select,{a:registry[a] for a in allowed})
                if any(a.area not in allowed for a in brief.allocations):
                    st.error("Der Vorschlag enthält nicht verfügbare Fachrichtungen.")
                    return
                apply_description(dict(areas=[a.area for a in brief.allocations],count=brief.total,
                                       maximum=brief.max_visits,quotas={a.area:a.count for a in brief.allocations}))
    st.session_state.setdefault("areas",list(pools))
    if set(st.session_state.areas)-set(allowed):
        st.session_state.areas=[a for a in st.session_state.areas if a in allowed]
    left,right=st.columns([3,1])
    areas=left.multiselect("Medizinische Fachrichtungen",allowed,key="areas",placeholder="Fachrichtung wählen")
    st.session_state.setdefault("total",24)
    total=right.number_input("Anzahl der Rechnungen",1,10000,key="total")
    a,b,_=st.columns([2,2,3])
    a.button("Alle Fachrichtungen auswählen",on_click=st.session_state.update,args=({"areas":allowed},))
    b.button("Auswahl zurücksetzen",on_click=st.session_state.update,args=({"areas":[]},))
    split=st.radio("Verteilung der Fachrichtungen",["Gleichmäßig verteilen","Individuelle Verteilung"],horizontal=True,key="split")
    quotas={}
    if areas and total>=len(areas):
        quotas=distribute(total,areas)
        if split.startswith("Individuell"):
            cols=st.columns(min(3,len(areas)))
            for i,area in enumerate(areas):
                k="amount_"+area
                st.session_state.setdefault(k,quotas[area])
                quotas[area]=cols[i%len(cols)].number_input(area,1,10000,key=k)
            st.caption(f"Zugeordnet · {sum(quotas.values())} von {total} Rechnungen")
        else:
            st.caption(" · ".join(f"{n} × {a}" for a,n in quotas.items()))
    with st.expander("Erweiterte Einstellungen"):
        left,right=st.columns(2)
        st.session_state.setdefault("maximum",5)
        maximum=left.number_input("Maximale Anzahl der Besuche",1,8,key="maximum")
        seed=right.number_input("Zufallsstartwert (Seed)",0,2147483647,42)
        period=left.date_input("Leistungszeitraum",(date.today()-timedelta(days=30),date.today()),format="DD.MM.YYYY")
        ages=right.slider("Altersbereich",18,120,(18,90))
        layouts=st.multiselect("Dokumentlayouts",list(LAYOUTS),default=list(LAYOUTS),format_func=LAYOUTS.get)
        style=st.selectbox("Komplexität der Behandlungsfälle",["Gemischt","Ein Besuch","Mehrere Besuche"]+([] if ai else ["Fallprofile mit Eingriffen","Eigene Fallauswahl"]))
        selected=None
        if style in ("Eigene Fallauswahl","Fallprofile mit Eingriffen"):
            eligible=[k for k,p in profiles.items() if p["specialty"] in areas and len(p["days"])<=maximum
                      and (style=="Eigene Fallauswahl" or p.get("surgery"))]
            selected=st.multiselect("Fallprofile",eligible,default=eligible,
                                    format_func=lambda k: profiles[k].get("label",profiles[k]["title"]))
            if style.startswith("Fallprofile"):
                st.caption("Für Eingriffe nur Augenheilkunde auswählen und mindestens 21 Tage vorsehen.")
        delivery=st.radio("Downloadformat",["both","pdf","json"],horizontal=True,
                          format_func={"both":"PDF + JSON","pdf":"PDF","json":"JSON"}.get) if ai else "both"
        saved=st.file_uploader("Gespeicherten Generierungsplan laden",type="json")
        demo=st.checkbox("Gespeicherten Qwen-Plan mit fünf Fachrichtungen verwenden")
    blob = (root.parent/"examples/request-planning/qwen-five-areas.json").read_bytes() if demo else saved.getvalue() if saved else None
    invalidate((mode,text,provider,model,rev,experimental,tuple(quotas.items()),total,period,ages,maximum,seed,layouts,style,selected,delivery,blob))
    issues=list(info["issues"])
    if not quotas or sum(quotas.values())!=total:
        issues.append("Bitte die Rechnungsanzahl vollständig und mit mindestens einer Rechnung je Fachrichtung verteilen.")
    if ai and text.strip() and not info["areas"]:
        st.info("Keine Fachrichtung eindeutig erkannt. Bitte einen Vorschlag abrufen oder die Auswahl bestätigen.")
        if not st.checkbox("Die gewählten Fachrichtungen für diese Beschreibung verwenden",key="confirm_"+str(hash(text))):
            issues.append("Bitte die Fachrichtungen bestätigen.")
    if info["count"] and total!=info["count"] or info["areas"] and set(info["areas"])!=set(areas) or info["quotas"] and quotas!=info["quotas"]:
        issues.append("Beschreibung und Auswahl weichen voneinander ab. Angaben übernehmen oder Beschreibung ändern.")
    if ai and info["issues"]:
        st.caption("Verfügbare Fachrichtungen · "+", ".join(allowed))
    low=max(info["minimum"],2 if style=="Mehrere Besuche" or info["repeat"] else 1)
    high=1 if style=="Ein Besuch" else info["maximum"] or maximum
    if low>high or high>maximum or info["maximum"] and high!=info["maximum"]:
        issues.append("Besuchszahl und Komplexität widersprechen sich. Bitte die erweiterten Einstellungen prüfen.")
    if not layouts or len(period)!=2 or (period[1]-period[0]).days not in range(high-1,181):
        issues.append("Bitte ein Layout und einen Zeitraum von höchstens 180 Tagen mit genügend Besuchstagen wählen.")
    if ai and total>30:
        st.info("Die KI plant bis zu drei Rechnungen je Modellaufruf. Für große Mengen zuerst einen kleinen Probelauf durchführen.")
    if ai and not (select and text.strip()):
        issues.append("Für die KI-Planung sind ein erreichbares Modell und eine Beschreibung erforderlich.")
    if selected==[]:
        issues.append("Bitte mindestens ein Fallprofil auswählen.")
    if blob:
        issues=[]
        st.info("Gespeicherte vollständige Pläne haben Vorrang vor den Eingabefeldern.")
    for issue in issues:
        st.warning(issue)
    ready = st.session_state.get("proposal")
    if st.button("Plan neu erstellen" if ready else "Generierungsplan erstellen",type="primary" if not ready else "secondary",disabled=bool(issues)):
        st.session_state.pop("proposal",None)
        st.session_state.pop("created",None)
        started=perf_counter()
        options=dict(count=total,period_start=period[0] if period else date.today(),period_end=period[-1] if period else date.today(),
                     age_min=ages[0],age_max=ages[1],max_visits=high,seed=seed,document_layouts=layouts)
        with st.spinner("Generierungsplan wird erstellt …"):
            if blob:
                data=json.loads(blob)
                if "studio_settings" in data:
                    settings=data["studio_settings"]
                    quotas=settings["quotas"]
                    options.update(quotas=quotas,count=sum(quotas.values()),period_start=date.fromisoformat(settings["start"]),
                                   period_end=date.fromisoformat(settings["end"]),seed=settings["seed"],max_visits=settings["max_visits"],
                                   age_min=settings["ages"][0],age_max=settings["ages"][1],document_layouts=settings["layouts"])
                    data=data["plan"]
                plan=read_plan(json.dumps(data))
            elif ai:
                brief=Brief(total=total,allocations=[Allocation(area=a,count=n) for a,n in quotas.items()],min_visits=low,max_visits=high)
                plan=Recipe(request=text,brief=brief,mode="experimental" if experimental else "verified",
                            start=period[0],end=period[1],seed=seed,provider=provider,model=model,model_revision=rev,
                            delivery=delivery,layouts=layouts,ages=list(ages),rules=rule_versions())
                plan=build_ai(plan,select,catalog,registry)
            else:
                options["quotas"]=quotas
                if selected:
                    plan,_=choose_cases(selected,profiles,areas,high,(period[1]-period[0]).days,None,"")
                else:
                    plan=offline_training_plan({a:pools[a] for a in areas},high)
                    plan.pools=[p for p in plan.pools if len(p.visits)>=low]
            if isinstance(plan,Recipe):
                options.update(count=plan.brief.total,period_start=plan.start,period_end=plan.end,seed=plan.seed,
                               max_visits=plan.brief.max_visits,age_min=plan.ages[0],age_max=plan.ages[1])
                options.pop("document_layouts",None)
            options["plan"]=plan
        with st.spinner("Generierungsplan wird validiert …"):
            summary=preview(options,catalog,library)
        options["planning_stats"]=dict(seconds=round(perf_counter()-started,2),provider="Gespeicherter Plan" if blob else provider,
                                       corrections=sum("error" in h for h in getattr(plan,"history",[])))
        st.session_state.proposal=(options,summary)
    if "proposal" not in st.session_state:
        return
    options,summary=st.session_state.proposal
    plan=options["plan"]
    st.subheader("Generierungsplan prüfen")
    if isinstance(plan,Recipe) and plan.mode=="experimental":
        st.warning("Experimenteller Datensatz. Die Anwendbarkeit der GOÄ ist nicht bestätigt.")
    st.success(f"Struktur geprüft · {options['count']} Rechnungen · {options['planning_stats']['provider']} {getattr(plan,'model','')}")
    chosen=options.get("document_layouts") or getattr(plan,"layouts",None) or list(LAYOUTS)
    st.caption(" · ".join(LAYOUTS[k] for k in chosen)+f" · {options['period_start']:%d.%m.%Y} bis {options['period_end']:%d.%m.%Y}")
    st.dataframe([{"Fachrichtung":a,"Rechnungen":v["count"],"GOÄ-Ziffern":", ".join(sorted(v["codes"])),
                   "Besuchsfolgen (Auszug)":" | ".join(list(v["patterns"])[:3])} for a,v in summary.items()],hide_index=True)
    st.caption("Ein Pfeil trennt Besuche, ein Pluszeichen verbindet Leistungen desselben Besuchs. Bei Operationen sind die möglichen Ziffern des Profils angegeben.")
    if isinstance(plan,Recipe) and not blob:
        with st.expander("Fachrichtung nachbearbeiten"):
            area=st.selectbox("Fachrichtung",list(summary))
            note=st.text_input("Änderungswunsch")
            if st.button("Nur diese Fachrichtung neu planen"):
                restarted=perf_counter()
                candidate=plan.model_copy(deep=True)
                candidate.refinements[area]=note
                candidate=build_ai(candidate,select,catalog,registry,area)
                updated=dict(options,plan=candidate)
                updated["planning_stats"]=dict(options["planning_stats"],corrections=sum("error" in h for h in candidate.history),
                                                seconds=round(options["planning_stats"]["seconds"]+perf_counter()-restarted,2))
                st.session_state.proposal=(updated,preview(updated,catalog,library))
                st.session_state.pop("created",None)
                st.rerun()
    if "created" not in st.session_state and st.button("Datensatz generieren",type="primary"):
        progress=st.progress(0,text="Rechnungen werden generiert …")
        def update(done,count):
            progress.progress(done/count,text=f"Rechnungen werden generiert … {done}/{count}" if done<count else "PDF- und JSON-Dateien werden geprüft …")
        with st.spinner("Datensatz wird vorbereitet …"):
            report=training.run_training_dataset(**options,catalog=catalog,library=library,output_root=root,progress=update)
        progress.empty()
        st.session_state.created=report["run_dir"]
        st.session_state.current=report["run_dir"]
        st.rerun()
    if "created" in st.session_state:
        st.success("Datensatz erstellt und technisch geprüft.")
        st.caption("Die technische Prüfung bestätigt keine vollständige medizinische oder rechtliche Korrektheit.")
        st.button("Ergebnisse analysieren",type="primary",on_click=st.session_state.update,args=({"page":"Datensatz analysieren"},))
