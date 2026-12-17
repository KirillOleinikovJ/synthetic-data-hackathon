import json
import os
from datetime import date,timedelta

import streamlit as st
from invoice_gen.cohorts import Cohort,load_outpatient_modules
from invoice_gen.integrity import verify_invoice_zip
from invoice_gen.llm_client import client_from_env
from invoice_gen.pipeline import diagnostic_profiles_by_code,run_batch
from invoice_gen.recipes import DiagnosticRecipe
from invoice_gen.request_planner import reference_matches
from invoice_gen.timelines import PatientTimeline,VisitStep
import zipfile
from pathlib import Path
def _zip_run(run_dir: Path) -> bytes:
    import io

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(run_dir.iterdir()):
            if path.is_file() and path.name not in {"report.json", "cohort.json"}:
                archive.write(path, arcname=path.name)
    return buffer.getvalue()


def specialty_options(catalog, library, modules):
    invoices = {}
    for scenario in library.scenarios:
        name = scenario.specialty or catalog.specialty
        label = library.specialty_labels.get(name, name)
        invoices.setdefault(label, []).append(scenario.id)

    areas = {
        key: tuple(dict.fromkeys(modules["modules"][module]["specialty"] for module in group["modules"]))
        for key, group in modules["groups"].items()
    }
    cohorts = {}
    for names in areas.values():
        label = " + ".join([names[0], *(name.lower() for name in names[1:])])
        cohorts[label] = tuple(key for key, members in areas.items() if set(members) <= set(names))
    return invoices, cohorts



def settings(catalog,library,root):
    tool=st.selectbox("Konfiguration und Werkzeuge",["KI-Anbieter","Fallbibliothek","GOÄ-Katalog","Spezialprofile",
        "Exakte Leistungszahlen","Patientenverläufe","Patientenkohorten","Archiv prüfen","Leistungsplan wiederholen"],key="studio_tool")
    if tool=="KI-Anbieter":
        st.write("**Lokales KI-Modell (Ollama)**")
        st.caption("Ollama starten und das gewünschte Modell installieren. Die Modellauswahl erfolgt beim Erstellen des Datensatzes.")
        st.code("ollama pull qwen2.5:3b")
        st.write("**Google Gemini**")
        st.session_state.gemini_key=st.text_input("API-Schlüssel für diese Sitzung",type="password",
            value=st.session_state.get("gemini_key",""),help="Alternativ GEMINI_API_KEY in der lokalen .env hinterlegen.")
        st.caption("Modell · "+os.getenv("GEMINI_MODEL","gemini-3.5-flash-lite"))
        st.write("**OpenAI-kompatible API**")
        st.caption("OPENAI_API_KEY und OPENAI_MODEL in .env setzen. Für eigene Endpunkte zusätzlich OPENAI_BASE_URL angeben. Anschließend die Anwendung neu starten.")
        return
    if tool=="Fallbibliothek":
        from invoice_gen.training import training_offerings
        from invoice_gen.case_profiles import case_profiles
        profiles=case_profiles(catalog,library,training_offerings(catalog,library))
        area=st.selectbox("Fachrichtung",sorted({p["specialty"] for p in profiles.values()}))
        keys=[k for k,p in profiles.items() if p["specialty"]==area]
        key=st.selectbox("Fallprofil",keys,format_func=lambda k:profiles[k].get("label",profiles[k]["title"]))
        profile=profiles[key]
        st.write("Besuchstage ab Erstbesuch",profile["days"])
        st.write("Mögliche GOÄ-Ziffern"," · ".join(profile["codes"]))
        demo=root.parent/"examples/visit-batch"
        item=next((i for i in json.loads((demo/"report.json").read_bytes())["invoices"] if i["scenario"]==key),None)
        if item:
            st.pdf(str(demo/"pairs"/item["files"]["pdf"]),height=520)
            with st.expander("Referenz anzeigen"):
                st.json(json.loads((demo/"pairs"/item["files"]["json"]).read_bytes()))
        return
    if tool=="GOÄ-Katalog":
        term=st.text_input("Ziffer oder Suchbegriff",value="651")
        hits=reference_matches(term,100)
        st.caption("Katalogtreffer allein bedeuten keine Freigabe zur Generierung.")
        st.dataframe([{"GOÄ":r["code"],"Leistung":r["description"],"Punkte":r["points"],"Abschnitt":r["section"]} for r in hits])
        return
    if tool=="Archiv prüfen":
        archive=st.file_uploader("Rechnungsarchiv",type="zip")
        report=st.file_uploader("Originalbericht",type="json")
        if archive and report:
            rows=verify_invoice_zip(archive,json.loads(report.getvalue()))
            bad=[r["File"] for r in rows if r["Status"]!="Matches report"]
            if bad:
                st.error("Fehlende, zusätzliche oder geänderte Dateien")
                st.write(bad)
            else:
                st.success(f"Alle {len(rows)} Dateien stimmen mit dem Bericht überein.")
        return
    if tool=="Leistungsplan wiederholen":
        upload=st.file_uploader("Gespeicherter Leistungsplan",type="json")
        if upload and st.button("Leistungsplan ausführen"):
            result=DiagnosticRecipe.model_validate_json(upload.getvalue()).generate(catalog,library,root)
            st.session_state[tool]=result
    else:
        _special_batch(tool,catalog,library,root)
    if result:=st.session_state.get(tool):
        folder=Path(result["run_dir"])
        st.metric("Exportierte Rechnungen",result["quality"]["invoices_exported"])
        st.download_button("Rechnungen herunterladen",lambda:_zip_run(folder),file_name="rechnungen.zip")
        st.download_button("Validierungsbericht herunterladen",(folder/"report.json").read_bytes,file_name="report.json")
        if "cohort" in result:
            st.download_button("Kohorte herunterladen",(folder/result["cohort"]["file"]).read_bytes,file_name="cohort.json")
        if "recipe" in result:
            st.download_button("Leistungsplan herunterladen",json.dumps(result["recipe"]),file_name="recipe.json")
        if "patient_timelines" in result:
            st.download_button("Patientenverläufe herunterladen",json.dumps(result["patient_timelines"]),file_name="verlaeufe.json")
        st.dataframe([{"Rechnung":row["invoice_number"],"Patient":row["patient_id"],"GOÄ":row["codes"],
                       "Betrag (€)":row["gross_eur"]} for row in result["invoices"]],hide_index=True)
        st.download_button("Verknüpfte Falldaten herunterladen",json.dumps(result["invoices"],default=str),file_name="faelle.json")


def _special_batch(tool,catalog,library,root):
    period=st.date_input("Leistungszeitraum",(date.today()-timedelta(days=60),date.today()))
    if len(period)!=2:
        return
    ages=st.slider("Alter",18,95,(45,85))
    seed=st.number_input("Zufallsstartwert",0,2147483647,42)
    formats={"PDF + JSON":("pdf","json"),"PDF":("pdf",),"JSON":("json",)}
    fmt=st.radio("Dateiformat",list(formats),horizontal=True)
    params=dict(scenario_id=library.ids()[0],mode="rule-based",user_request="",catalog=catalog,library=library,
                period_start=period[0],period_end=period[1],age_min=ages[0],age_max=ages[1],
                output_root=root,seed=seed,export_formats=formats[fmt])
    codes=sorted(diagnostic_profiles_by_code(library),key=int)
    services=catalog.by_code()
    def label(c):
        return c+" · "+services[c].description
    if tool in ("Spezialprofile","Patientenkohorten") and os.getenv("OPENAI_API_KEY") and os.getenv("OPENAI_MODEL"):
        if st.checkbox("Externe KI verwenden · "+os.getenv("OPENAI_MODEL")):
            params.update(mode="llm",client=client_from_env(),model_name=os.getenv("OPENAI_MODEL"))
    if tool=="Patientenkohorten":
        config=load_outpatient_modules()
        names=["Herzinsuffizienz","Chronische Nierenerkrankung","Beide Erkrankungen"]
        counts={k:st.number_input(name,0,50,1) for k,name in zip(config["groups"],names)}
        follow=st.number_input("Tage bis zur Kontrolle (0 ohne Kontrolle)",0,365,30)
        if not 1<=sum(counts.values())<=(10 if params["mode"]=="llm" else 50):
            st.info("Bitte 1 bis 50 Personen wählen, bei KI höchstens 10.")
            return
        cohort=Cohort(config,counts,follow or None)
        params.update(cohort=cohort,scenario_id=cohort.assignment[0],count=sum(counts.values()),
                      period_end=period[0],user_request="Ambulante Beratung für die ausgewählte Kohorte.")
    elif tool=="Patientenverläufe":
        patients=st.number_input("Personen",1,50,3)
        length=st.number_input("Besuche pro Person",2,8,3)
        steps=[]
        for i in range(length):
            a,b=st.columns([3,1])
            code=a.selectbox(f"Leistung beim {i+1}. Besuch",codes,index=i,format_func=label)
            day=b.number_input(f"Tag des {i+1}. Besuchs",0,3650,7*i,disabled=i==0)
            steps.append(VisitStep(code=code,day_offset=day))
        params.update(timeline=PatientTimeline(patients=patients,steps=tuple(steps)),scenario_id="",count=patients*length,
                      diagnostic_consultation="without")
    elif tool=="Exakte Leistungszahlen":
        selected=st.multiselect("Diagnostische Leistungen",codes,format_func=label)
        targets={c:st.number_input("Rechnungen mit GOÄ "+c,1,100,1) for c in selected}
        params.update(service_targets=targets,count=sum(targets.values()))
        if not 1<=params["count"]<=100:
            st.info("Bitte insgesamt 1 bis 100 Rechnungen vorsehen.")
            return
    else:
        random=st.checkbox("Zufällige Auswahl aus allen geeigneten Profilen")
        ids=[] if random else st.multiselect("Fallprofile",library.ids(),format_func=lambda k:library.by_id(k).label)
        if not random and not ids:
            return
        params.update(scenario_ids=ids or None,random_scenarios=random,scenario_id=ids[0] if ids else library.ids()[0],
                      count=st.number_input("Rechnungen",1,10 if params["mode"]=="llm" else 100,3),
                      user_request=st.text_area("Fallbeschreibung für die KI") if params["mode"]=="llm" else "")
    if tool in ("Spezialprofile","Exakte Leistungszahlen") and params["mode"]=="rule-based":
        params["diagnostic_consultation"]=st.radio("Zusätzliche Beratung",["vary","with","without"],
                    format_func={"vary":"Variabel","with":"Mit Beratung","without":"Ohne Beratung"}.get)
    if st.button("Spezialdatensatz erstellen",type="primary"):
        st.session_state.pop(tool,None)
        st.session_state[tool]=run_batch(**params)
