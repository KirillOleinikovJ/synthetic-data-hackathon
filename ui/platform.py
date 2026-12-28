import json
from pathlib import Path

import streamlit as st

from usecases.spec import car,claims,rental,saved,Plan
from invoice_gen.request_ui import create
from invoice_gen.line_evaluation_ui import show_line_evaluation,show_history
from ui.analysis import analyse,metrics
from ui.designer import design
from ui.special import settings

MED="Medizinische Rechnungen"
OTHER="Weitere Dokumente"
CUSTOM="Eigene Vorlage entwerfen"


def templates(root):
    entries={MED:None,**{s.name:s for s in (car(),claims(),rental())},CUSTOM:None}
    for spec in saved(root):
        entries[f"{spec.name} · gespeichert · {spec.id[:5]}"]=spec
    return entries


def load_demo():
    choice=st.session_state.demo_choice
    st.session_state.page="Datensatz erstellen"
    st.session_state.usecase=CUSTOM if choice=="Eigene Dokumentvorlage" else choice
    st.session_state.demo_ready=choice


def home(root,entries,catalog,library):
    st.subheader("Welche Dokumente möchten Sie erzeugen?")
    left,right=st.columns([2,1],vertical_alignment="bottom")
    left.selectbox("Beispiel",[MED,"Versicherungsschäden","Eigene Dokumentvorlage"],key="demo_choice")
    right.button("Beispiel ausprobieren",type="primary",on_click=load_demo,width="stretch")
    st.button("Neuen Datensatz erstellen",on_click=st.session_state.update,
              args=({"page":"Datensatz erstellen","usecase":MED},))
    st.write("**Anwendungsfälle**")
    for i,name in enumerate(entries):
        if i%3==0:
            columns=st.columns(3)
        columns[i%3].button(name,width="stretch",key="home_"+name,on_click=st.session_state.update,
                          args=({"page":"Datensatz erstellen","usecase":name},))
    st.subheader("Zuletzt erstellt")
    folders=sorted([*root.glob("training-*/report.json"),*root.glob("documents-*/report.json")],
                   key=lambda p:p.stat().st_mtime_ns,reverse=True)
    if not folders:
        st.info("Hier erscheinen Ihre Datensätze nach der ersten Generierung.")
    for path in folders[:5]:
        folder=path.parent
        medical=folder.name.startswith("training-")
        try:
            from ui.analysis import read_report
            report=read_report(path,path.stat().st_mtime_ns)
            status=(report.get("quality") or {}) if medical else report
            if medical and (folder/"quality.json").exists():
                status=json.loads((folder/"quality.json").read_bytes())
            label="Fehler" if status.get("errors") else "Geprüft" if "errors" in status else "Prüfung offen"
            name=MED if medical else report["name"]
            stamp=folder.name.split("-")[1]
            clock=folder.name.split("-")[2]
            summary=f"{stamp[6:8]}.{stamp[4:6]}.{stamp[:4]} {clock[:2]}:{clock[2:4]}{'' if medical else ' UTC'}   ·   {name}   ·   {report['count']} Dokumente   ·   {label}"
        except (OSError,ValueError,KeyError):
            st.warning("Ein lokaler Bericht ist nicht lesbar.")
            continue
        target={"page":"Meine Datensätze","workspace":MED if medical else OTHER}
        target["current" if medical else "chosen_run"]=folder
        st.button(summary,key=str(folder),on_click=st.session_state.update,args=(target,),width="stretch")
    with st.expander("Einstellungen und Spezialwerkzeuge"):
        settings(catalog,library,root)


def wizard(root,entries,catalog,library):
    st.subheader("1 · Datensatz beschreiben")
    name=st.selectbox("Dokumenttyp",list(entries),key="usecase")
    if st.session_state.get("last_case")!=name:
        for key in ("proposal","created","draft","proof","published","med_sample"):
            st.session_state.pop(key,None)
        st.session_state.last_case=name
    demo=st.session_state.pop("demo_ready",None)
    if demo:
        for key in ("proposal","created","draft","proof","published","med_sample"):
            st.session_state.pop(key,None)
        if name==MED:
            st.session_state.update(total=10,medical_text="Erstelle 10 Rechnungen: 3 Kardiologie, 3 Pneumologie, 2 HNO und 2 Augenheilkunde.",
                areas=["Kardiologie","Pneumologie","Hals-Nasen-Ohrenheilkunde","Augenheilkunde"],split="Individuelle Verteilung",
                amount_Kardiologie=3,amount_Pneumologie=3,amount_Augenheilkunde=2,maximum=5)
            st.session_state["amount_Hals-Nasen-Ohrenheilkunde"]=2
            st.info("Offline-Beispiel · Die gespeicherte Vergleichsauswertung finden Sie unter Qualität & Evaluation → Modellbewertung → Offline-Beispiel.")
        else:
            st.session_state.example_text=("Erstelle 10 Versicherungsschäden als CSV und JSON." if name!=CUSTOM else
                                           "Erstelle 10 Mietrechnungen mit verschiedenen Zahlungszeiträumen.")
    if name==MED:
        create(catalog,library,root)
    else:
        design(root,entries[name])


def documents(root,quality=False):
    folders=[p.parent for p in sorted(root.glob("documents-*/report.json"),reverse=True)]
    if not folders:
        st.info("Noch keine Datensätze. Wählen Sie auf der Startseite zum Beispiel die Kfz-Rechnung.")
        return
    reports={p:json.loads((p/"report.json").read_bytes()) for p in folders}
    def title(p):
        r=reports[p]
        return f"{r['created'][:19].replace('T',' ')} UTC · {r['name']} · {r['count']} Dokumente · {p.name[-5:]}"
    if st.session_state.get("chosen_run") not in folders:
        st.session_state.chosen_run=folders[0]
    folder=st.selectbox("Datensatz",folders,key="chosen_run",format_func=title)
    r=reports[folder]
    plan=Plan.model_validate_json((folder/"plan.json").read_bytes())
    st.subheader(r["name"])
    metrics([("Dokumente",r["count"]),("Fehler beim Export",len(r["errors"])),
             ("Strukturen",r["unique"]),("Wiederholungen",r["duplicates"])])
    st.caption("Eine Struktur umfasst die vorhandenen Felder und die Reihenfolge der Positionsarten. Andere Namen, Beträge und Layouts allein zählen nicht als neue Struktur.")
    view="Prüfbericht" if quality else st.radio("Ansicht",["Dokumente","Prüfbericht","Downloads"],horizontal=True)
    if view=="Dokumente":
        if "CSV" in plan.spec.formats:
            import csv
            from itertools import islice
            with (folder/"data.csv").open(encoding="utf-8-sig",newline="") as handle:
                st.dataframe(list(islice(csv.DictReader(handle,delimiter=";"),20)),hide_index=True)
        i=st.number_input("Dokumentnummer",1,r["count"],1)
        ident=f"DOC-{i:06d}"
        left,right=st.columns(2) if plan.spec.layouts else (None,st.container())
        if left:
            pdf=folder/"pairs"/(ident+".pdf")
            left.pdf(str(pdf),height=520)
            left.download_button("PDF herunterladen",pdf.read_bytes,file_name=pdf.name)
        ref=folder/"pairs"/(ident+".json")
        right.json(json.loads(ref.read_bytes()),expanded=1)
        right.download_button("JSON herunterladen",ref.read_bytes,file_name=ref.name)
    elif view=="Prüfbericht":
        st.caption("Prüfstand beim Export. Ein technischer Erfolg ist keine rechtliche Freigabe.")
        st.dataframe([{"Prüfung":k,"Ergebnis":f"{n} bestanden" if n is not None else "Nicht geprüft"}
                      for k,n in r["checks"].items()],hide_index=True)
        st.write("**Dokumente je Feld**")
        st.bar_chart([{"Feld":k,"Anzahl":v} for k,v in r["fields"].items()],x="Feld",y="Anzahl",color="#00766E",horizontal=True)
        for k,values in {**r["distributions"],"Layouts":r["layouts"]}.items():
            if values:
                st.write(k+" · "+", ".join(f"{key} ({n})" for key,n in values.items()))
        if r["missing"]:
            st.warning("Nicht vertretene Felder · "+", ".join(r["missing"]))
        if r["usage"]:
            st.caption(f"Entwurf mit {r['usage']['model']} · {r['usage']['calls']} Aufrufe · Kosten unbekannt")
    else:
        for name,label in [("dataset.zip","Gesamten Datensatz"),("data.csv","Tabelle"),("plan.json","Generierungsplan"),
                           ("report.json","Prüfbericht"),("manifest.jsonl","Dateiverzeichnis")]:
            path=folder/name
            if path.exists():
                st.download_button(label+" herunterladen",path.read_bytes,file_name=name,on_click="ignore")
        st.download_button("Vorlage herunterladen",plan.spec.model_dump_json(indent=2),file_name="vorlage.json")
        if st.button("Vorlage zur Bibliothek hinzufügen"):
            from usecases.spec import save
            save(root,plan.spec)
            st.success("Vorlage gespeichert.")


def score_documents(root):
    from usecases.evaluate import evaluate
    from ui.designer import key_for
    folders=[p.parent for p in sorted(root.glob("documents-*/report.json"),reverse=True)]
    if not folders:
        st.info("Erstellen Sie zuerst einen Datensatz mit einer Dokumentvorlage.")
        return
    folder=st.selectbox("Referenzdatensatz",folders,format_func=lambda p:json.loads((p/"report.json").read_bytes())["name"]+" · "+p.name)
    plan=Plan.model_validate_json((folder/"plan.json").read_bytes())
    st.caption("Eine JSON-Liste mit einer Vorhersage je Dokument und id wie DOC-000001 laden. Positionen werden in Reihenfolge verglichen, Wiederholungen einzeln. Feldwerte und Datentypen müssen exakt stimmen. Technische Kennungen und Layouts sind vom Ergebnis ausgenommen.")
    uploaded=st.file_uploader("Vorhersagen (JSON, bis 10 MB)",type="json")
    if not uploaded:
        return
    if uploaded.size>10_000_000:
        st.error("Bitte höchstens 10 MB hochladen.")
        return
    stamp=key_for(folder,uploaded.file_id)
    if st.button("Bewertung starten",type="primary"):
        st.session_state.generic_score=(stamp,evaluate(folder,plan,json.loads(uploaded.getvalue())))
    if st.session_state.get("generic_score",(None,))[0]!=stamp:
        return
    r=st.session_state.generic_score[1]
    metrics([(label,f"{r[k]:.1%}" if r[k] is not None else "–") for k,label in [
        ("precision","Präzision"),("recall","Trefferquote"),("f1","F1 der Feldwerte"),
        ("documents","Exakte Dokumente"),("lines","Exakte Positionen")]]+
        [("Fehlende Positionen",r["missing"]),("Zusätzliche Positionen",r["extra"]),("Fehlerhafte Positionen",r["wrong"])])
    st.dataframe([{"Feld":f,"Genauigkeit":f"{n:.1%}"} for f,n in r["fields"].items()],hide_index=True)
    if r["examples"]:
        st.write("Abweichungen · erste 100")
        st.dataframe(r["examples"],hide_index=True)
    st.download_button("Bewertung herunterladen",json.dumps(r,ensure_ascii=False),file_name="bewertung.json")


def workspace(root,catalog,quality=False,library=None):
    if quality:
        from ui import research
        section=st.segmented_control("Ansicht",["Datenqualität","Modellbewertung","Experimente"],
                                     default="Datenqualität",width="stretch",key="quality_tab")
        if section!="Modellbewertung":
            st.session_state.running=None
        if section=="Experimente":
            return research.experiments(root)
        if section=="Modellbewertung":
            task=st.selectbox("Auswertung",["Automatische Auswertung","Medizinische Positionen bewerten","Weitere Dokumente bewerten","Bewertungen vergleichen","Offline-Beispiel"])
            if task!="Automatische Auswertung":
                st.session_state.running=None
            if task=="Medizinische Positionen bewerten":
                return show_line_evaluation()
            if task=="Weitere Dokumente bewerten":
                return score_documents(root)
            if task=="Bewertungen vergleichen":
                return show_history(root)
            if task=="Offline-Beispiel":
                saved={"Tabellenregeln · 10 PDF":"evaluation.json","Qwen2.5:3B · 5 PDF":"qwen-batch.json",
                       "Qwen liest Ziffern · 10 PDF":"hybrid.json","Qwen wählt Spalte · 10 PDF":"columns.json","OCR + Qwen · 1 Scan":"ocr-qwen.json"}
                example=st.radio("Gespeichertes Ergebnis",list(saved),horizontal=True)
                file=saved[example]
                st.caption("Gespeichertes Ergebnis · kein Live-Aufruf. Die Tabellenregeln kennen die Studio-Layouts.")
                if file=="columns.json":
                    st.caption("Die KI unterscheidet Ziffer und Menge anhand der Überschriften. Python liest die Werte. Nur für bekannte Studio-Tabellen.")
                if file=="hybrid.json":
                    st.caption("Qwen liest die Ziffernfolge. Die übrigen Werte kommen aus dem Tabellenparser. Die ersten fünf Dokumente entsprechen dem reinen Qwen-Test.")
                return research.show_score(json.loads((research.DEMO/file).read_bytes()))
            return research.automatic(root)
    st.session_state.setdefault("workspace",MED)
    choice=st.segmented_control("Dokumentgruppe",[MED,OTHER],key="workspace")
    if choice==OTHER:
        documents(root,quality)
    elif quality:
        research.quality(root,catalog,library)
    else:
        analyse(root,catalog)
