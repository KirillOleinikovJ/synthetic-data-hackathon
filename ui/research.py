"""University workflows. Never launch an experiment on page load."""
import csv
import json
import shutil
import hashlib
from collections import Counter
from io import StringIO
from pathlib import Path
from uuid import uuid4

import streamlit as st
from invoice_gen import benchmark, batch_extract
from invoice_gen.diversity import diversity, outcomes, sample_rows
from invoice_gen.scans import ocr_command
from invoice_gen.medical_v2 import coverage
from invoice_gen.request_planner import installed_models
from invoice_gen.training_plan import _ollama_training_planner
from invoice_gen.llm_client import LLMUnavailable
from invoice_gen.line_evaluation import FIELDS
from ui import evidence
from ui.labels import LAYOUTS, case_name, finding
from ui.analysis import metrics,read_report

BASE=Path(__file__).resolve().parents[1]
DEMO=BASE/"examples/university"


def datasets(root):
    return [DEMO,*[p.parent for p in sorted(root.glob("training-*/report.json"),reverse=True)]]


def select_folder(root,key):
    options=datasets(root)
    current=Path(st.session_state.get("current",DEMO))
    folder=st.selectbox("Datensatz",options,index=options.index(current) if current in options else 0,
        format_func=lambda p:"Hochschulbeispiel · 10 Rechnungen" if p==DEMO else p.name,key=key)
    file=folder/"report.json"
    return folder,read_report(file,file.stat().st_mtime_ns)


def percent(value):
    return f"{value:.1%}".replace(".",",") if value is not None else "–"


def summary_pdf(summary):
    from fpdf import FPDF
    pdf=FPDF()
    pdf.add_page()
    pdf.set_fill_color(17,47,75)
    pdf.set_text_color(255)
    pdf.set_font("Helvetica","B",17)
    pdf.cell(190,18,"  Synthetic Data Studio   /   Datenqualität",fill=True,new_x="LMARGIN",new_y="NEXT")
    pdf.ln(6)
    pdf.set_text_color(17,47,75)
    pdf.set_fill_color(236,246,246)
    pdf.set_font("Helvetica",size=11)
    for i,(name,value) in enumerate(summary.items()):
        text="keine Messung" if value is None else percent(value) if isinstance(value,float) else str(value)
        pdf.cell(132,10,"  "+name,fill=i%2==0)
        pdf.cell(58,10,text,fill=i%2==0,new_x="LMARGIN",new_y="NEXT")
    pdf.ln(8)
    pdf.multi_cell(180,6,"Die Validierungsquote bezieht sich auf alle Dokumente der letzten vollständigen Prüfung. Der Kataloganteil bezieht sich auf die im Projekt geprüften Diagnose- und Eingriffsprofile. Strukturwiederholungen zählen Belege jenseits der ersten gleichen Ziffernfolge je Fachrichtung und Termin. Synthetische Daten ohne klinischen Nachweis.")
    return bytes(pdf.output())


def quality(root,catalog,library):
    folder,r=select_folder(root,"quality_dataset")
    rows=r["invoices"]
    c=r["coverage"]
    qpath=folder/"quality.json"
    q=json.loads(qpath.read_bytes()) if qpath.is_file() else r.get("quality") or {}
    bad={e["invoice"] for e in q.get("errors",[])}
    n=len(rows)
    valid=(n-len(bad))/n if q.get("checked")==n and bad<={row["invoice_number"] for row in rows} else None
    diagnoses=Counter(i["diagnosis"] for i in rows if i.get("diagnosis"))
    scenario=Counter(i.get("indication") or i["scenario"] for i in rows)
    cap=coverage(catalog,library)
    used=set(c["billed_codes"])
    detail=diversity(rows)
    st.subheader("Wie verschieden sind die Rechnungen?")
    metrics([("Dokumente",n),("Leistungssets",detail["core"] if detail else None),
             ("Nur einmal enthalten",detail["singletons"] if detail else None),
             ("Mit gleichem Set",detail["repeated_documents"] if detail else None)])
    if detail:
        st.write(f"**{detail['repeated_documents']} von {n}** Rechnungen teilen ihre Leistungen mit mindestens einer weiteren Rechnung. "
                 f"Bei einer Rechnung pro Set blieben **{detail['core']}** übrig.")
        st.caption("Ein Set zählt jede GOÄ-Ziffer einmal, ohne Beratung (1), Reihenfolge, Patientendaten oder Layout. Wiederholte Leistungen können für das Training trotzdem wertvoll sein.")
        with st.expander("Welche Rechnungen ähneln sich?"):
            st.dataframe([{"GOÄ-Ziffern":x["codes"],"Häufigkeit":x["count"],"Beispiele":x["examples"]}
                          for x in detail["common"]],hide_index=True)
            st.write(f"{detail['ordered']} Abläufe mit Fachrichtung und Reihenfolge → "
                     f"{detail['combinations']} Kombinationen mit Wiederholungen → {detail['core']} Sets.")
            st.caption(f"{detail['shapes']} verschiedene Folgen von Positionszahlen pro Termin. Keine Aussage über die klinische Gleichheit.")
    else:
        st.info("Keine vollständigen Besuchsdaten für den Vergleich verfügbar.")
    st.subheader("Was wurde geprüft?")
    metrics([("Ohne technischen Befund",f"{n-len(bad)} / {n}" if valid is not None else None),
             ("Szenarien",len(scenario)),("GOÄ-Ziffern",len(used)),("Layouts",len(c["layouts"]))])
    st.caption("Letzter gespeicherter Prüflauf · "+str(q.get("at","Zeitpunkt unbekannt"))+
               ". Die Prüfung vergleicht Dateien und Abrechnungsregeln. Sie misst weder Modellgenauigkeit noch medizinische Plausibilität. Abgebrochene Läufe fehlen.")
    if q.get("errors"):
        st.error(f"{len(q['errors'])} Befunde im letzten Prüflauf. Details unter Prüfumfang und Vielfalt.")
    st.caption("Für die Erkennungsleistung unter Modellbewertung eine Auswertung starten. Medizinische Freigabe ausstehend.")
    if r.get("request_mode")=="experimental":
        st.warning("Experimentelle Fachrichtungen · Anwendbarkeit der GOÄ ungeprüft.")
    evidence.review(rows)
    amounts=Counter()
    for row in rows:
        if row.get("gross"):
            x=int(float(row["gross"])//50)*50
            amounts[f"{x}–{x+50} €"]+=1
    charts={"Fachrichtungen":c["specialties"],"Diagnosen und Anlässe":diagnoses,
        "Szenarien":{case_name(k):v for k,v in scenario.items()},"GOÄ-Ziffern":c["billed_codes"],"Beträge":amounts,"Positionen":c["lines"],
        "Besuche":c["visits"],"Layouts":{LAYOUTS.get(k,k):v for k,v in c["layouts"].items()},
        "Häufigkeit der Strukturen":Counter(str(x["count"]) for x in c.get("combinations",[])),
        "Prüffehler":Counter(finding(e["issue"]) for e in q.get("errors",[]))}
    selected=st.selectbox("Verteilung",list(charts))
    values=charts[selected]
    if values:
        st.bar_chart([{"Gruppe":str(k),"Anzahl":v} for k,v in values.items()],x="Gruppe",y="Anzahl",
                     horizontal=True,color="#00766E",height=min(440,120+35*len(values)))
    else:
        st.info("Keine Einträge im Bericht.")
    summary={"Dokumente":n,"Validierungsquote":valid,"Szenarien":len(scenario),
        "Anlässe":len(diagnoses) or None,"Häufigster Anlass (Anteil)":max(diagnoses.values())/n if diagnoses else None,
        "Identische PDF über Prüfsummen":n-len({i["sha256"]["pdf"] for i in rows}) if all(i.get("sha256") for i in rows) else None,
        "Strukturwiederholungen":n-c["unique_structures"],"Leistungskombinationen":c.get("unique_compositions_ignoring_visit_order"),
        "Kataloganteil":len(used&set(cap["checked"]))/len(cap["checked"]),
        "Abgelehnte Generierungsversuche":None,
        "Dokumente mit Zeilenprüfung":sum(i.get("line_audit_version")==1 for i in rows) if q.get("checked")==n else None}
    if detail:
        summary.update({"Verschiedene Leistungssets":detail["core"],"Rechnungen mit einmaligem Set":detail["singletons"],
                        "Rechnungen mit geteiltem Set":detail["repeated_documents"],"Weitere Belege je Set gesamt":detail["extra_copies"]})
    with st.expander("Prüfumfang und Vielfalt"):
        st.table([{"Kennzahl":k,"Wert":str(v) if v is not None else "–"} for k,v in summary.items()])
        st.caption(f"Kataloganteil bezieht sich auf {len(cap['checked'])} Ziffern in Diagnose- und Eingriffsprofilen. Die amtliche Momentaufnahme enthält {cap['snapshot']} Einträge. {cap['priced']} Tarifwerte sind im lokalen Katalog hinterlegt.")
        st.caption("Eine Struktur umfasst Fachrichtung und geordnete Ziffern je Termin. Eine Kombination ignoriert die Reihenfolge. Die Anlasskonzentration bezieht sich auf alle Rechnungen. Bei Scans gilt der Textabgleich für das digitale Original.")
        st.dataframe([{"Fachrichtung":a,"Vorgabe":(r.get("quotas") or {}).get(a),"Erzeugt":v} for a,v in c["specialties"].items()],hide_index=True)
        if q.get("findings"):
            st.dataframe([{"Regel":f["rule"],"Stufe":f["severity"],"Feld":f["field"],"Befund":f["message"],"Hinweis":f["resolution"]} for f in q["findings"]],hide_index=True)
        st.caption("Prüfstatus je aktivierter Einzelregel und verworfene Läufe sind im Archiv nicht vollständig erfasst.")
        ref=st.file_uploader("Autorisierte Vergleichszahlen nach Fachrichtung (JSON)",type="json",
                             help="Nur aggregierte Häufigkeiten je Fachrichtung hochladen.")
        if ref:
            obj=json.loads(ref.getvalue())
            if not isinstance(obj,dict) or not all(type(v)==int and v>=0 for v in obj.values()) or not sum(obj.values()):
                st.warning("Bitte positive Gesamtzahl und ganzzahlige Häufigkeiten verwenden.")
            else:
                st.dataframe([{"Fachrichtung":a,"Referenz":percent(obj.get(a,0)/sum(obj.values())),
                               "Datensatz":percent(c["specialties"].get(a,0)/n)} for a in set(obj)|set(c["specialties"])])
    st.caption("Interne Vielfalt synthetischer Daten. Die Übereinstimmung mit realen Versicherungsdaten und die klinische Plausibilität sind nicht nachgewiesen.")
    buf=StringIO()
    csv.writer(buf,delimiter=";").writerows([["Kennzahl","Wert"],*summary.items()])
    a,b,csv_pdf=st.columns(3)
    csv_pdf.download_button("Kurzbericht als PDF",summary_pdf(summary),file_name="qualitaet.pdf")
    a.download_button("Qualitätsbericht als CSV",buf.getvalue(),file_name="qualitaet.csv")
    b.download_button("Qualitätsbericht als JSON",json.dumps(dict(summary=summary,charts=charts,quality=q),ensure_ascii=False),file_name="qualitaet.json")
    if folder==DEMO:
        st.download_button("Offline-Beispiel mit PDF und JSON",(folder/"invoices.zip").read_bytes,file_name="beispiel.zip")


def models():
    try:
        return sorted(installed_models())
    except (LLMUnavailable,ValueError,KeyError):
        return []


def show_score(s):
    n=s["attempted"]
    exact,wrong,failed=outcomes(s)
    st.subheader("Wie viele Rechnungen wurden vollständig erkannt?")
    metrics([("Vollständig richtig",f"{exact} / {n}"),("Mit Abweichung",wrong),
             ("Nicht auswertbar",failed),("Laufzeit",f"{s['seconds']:.1f} s")])
    st.write(f"**{percent(exact/n)}** aller Versuche stimmen bei Nummer, Summe und allen Leistungszeilen überein. "
             f"{s['success']} von {n} Antworten waren auswertbar.")
    if failed:
        st.caption("Fehlgeschlagene Versuche bleiben im Nenner. Die Detailwerte darunter beziehen sich nur auf auswertbare Antworten.")
    for name,value in s["failed"].items():
        st.warning(f"{name} · {value}")
    failed_ids=[{"Rechnung":a["id"],"Problem":a["failure"]} for a in s.get("attempts",[]) if a.get("failure")]
    if failed_ids:
        with st.expander("Nicht auswertbare Rechnungen"):
            st.dataframe(failed_ids,hide_index=True)
    if not s["success"]:
        st.download_button("Fehlerbericht herunterladen",json.dumps(s,ensure_ascii=False),file_name="fehler.json")
        return
    st.markdown(f"**Detailwerte für {s['success']} auswertbare Antworten**")
    metrics([(label,percent(s[k])) for k,label in [("code_precision","Präzision"),("code_recall","Trefferquote"),
         ("code_f1","Mikro-F1"),("sets","Ziffernmenge exakt"),("exact_lines","Positionen exakt"),("exact","Rechnung exakt"),
         ("number","Rechnungsnummer"),("total","Gesamtbetrag")]])
    st.caption("Qualitätswerte nur für auswertbare Antworten. Exakt bedeutet korrekte Nummer, Summe und alle Leistungszeilen. Auslagen werden nicht einzeln bewertet.")
    st.write(f"Fehlend · {s['counts']['missing']}   |   Zusätzlich · {s['counts']['extra']}   |   Abweichend · {s['counts']['incorrect']}")
    item=st.selectbox("Rechnung im Vergleich",sorted(s["details"],key=lambda d:d["correct"]),format_func=lambda d:d["id"]+(" · korrekt" if d["correct"] else " · Fehler"))
    labels=dict(zip(FIELDS,("Datum","Ziffer","Menge","Faktor","Betrag")))
    def pair(k,a,b):
        return {"Feld":k,"Referenz":str(a),"Modellantwort":str(b),"Abweichung":"✓" if a==b else "⚠"}
    rows=[pair("Nummer",item["id"],item["number"]),pair("Summe",number_value(item["gross"]),number_value(item["answer"]))]
    for i,line in enumerate(item["rows"],1):
        for f in FIELDS:
            rows.append(pair(f"{i} · {labels[f]}",(line["reference"] or {}).get(f,"–"),(line["prediction"] or {}).get(f,"–")))
    st.dataframe(rows,hide_index=True)
    with st.expander("Feldgenauigkeit und Teilgruppen"):
        st.table([{"Feld":labels[f],"Genauigkeit":percent(v)} for f,v in s["field_accuracy"].items()])
        st.dataframe([{"Gruppe":k,**v} for k,v in s["groups"].items()],hide_index=True)
    st.download_button("Ergebnisse herunterladen",json.dumps(s,ensure_ascii=False,default=str),file_name="auswertung.json")


def number_value(value):
    return batch_extract.number(value)


def automatic(root):
    folder,report=select_folder(root,"extraction_folder")
    methods=["PDF-Text · Tabellenregeln","PDF-Text · Ollama","OCR · Tesseract und Ollama","PDF-Text · Tabellenregeln + Ollama"]
    method=st.selectbox("Extraktionsverfahren",methods)
    if method==methods[2] and not (ocr_command() and shutil.which("pdftoppm")):
        st.warning("Für OCR bitte Tesseract mit deutschem Sprachpaket und Poppler installieren.")
        return
    model=None
    if method!=methods[0]:
        available=models()
        if not available:
            st.info("Ollama ist nicht verfügbar. Bitte den lokalen Dienst starten.")
            return
        model=st.selectbox("Lokales Modell",available)
    variant=report.get("quality_mode","Digital")!="Digital" and st.checkbox("Dokumentvarianten verwenden",True)
    options=sorted({min(report["count"],n) for n in (5,20,50,100,200)})
    count=st.selectbox("Anzahl der Dokumente",options)
    if method==methods[3]:
        st.caption("Die KI wählt die Ziffernspalte anhand der Überschriften. Tabellenregeln lesen die Werte. Nur für digitale Studio-Layouts.")
    st.caption("Feste Zufallsstichprobe ohne Zurücklegen · Startwert 42")
    rows=sample_rows(report["invoices"],count)
    key=hashlib.sha256(str(("sample42",folder.name,method,model,count,variant)).encode()).hexdigest()[:16]
    base=root/"extractions"/key
    state=st.session_state
    jobs=sorted(base.glob("lauf-*"),key=lambda p:p.stat().st_mtime_ns,reverse=True)
    job=jobs[0] if jobs else None
    done=len(list(job.glob("*.json"))) if job else 0
    if state.get("running")!=key:
        state.running=None
    active=state.get("running")==key
    if active and st.button("Nach aktuellem Dokument anhalten"):
        state.running=None
        st.rerun()
    if not active and st.button("Auswertung fortsetzen" if 0<done<count else "Auswertung starten",type="primary"):
        if not job or done==count:
            job=base/("lauf-"+uuid4().hex)
            job.mkdir(parents=True)
            done=0
        state.running=key
        state.live=job
        active=True
    if active and done<count:
        st.progress(done/count,text=f"Live-Auswertung · {done} von {count}")
        select=benchmark._ollama_training_planner(model)[0] if model else None
        batch_extract.step(folder,rows[done],job/f"{done:04}.json",select,method==methods[2],variant,hybrid=method==methods[3])
        st.rerun()
    if done:
        state.running=None
        st.caption("Live-Auswertung" if state.get("live")==job else "Gespeichertes Ergebnis")
        attempts=[json.loads(p.read_bytes()) for p in sorted(job.glob("*.json"))]
        result=batch_extract.score(folder,rows,attempts)
        show_score(dict(result,method=method,model=model,dataset=folder.name,attempts=attempts,seed=42))


def comparison(rows):
    table=[]
    for name in ("Regelbasiert","KI-gestützt"):
        arm=[r for r in rows if r["method"]==name]
        eligible=[r for r in arm if r["status"]!="Eingabe abgelehnt"]
        if not arm:
            continue
        def rate(key):
            return sum(r[key] for r in eligible)/len(eligible) if eligible else None
        table.append({"Methode":name,"Anfragen":len(arm),"Erfüllt":sum(r["fulfilled"] for r in arm)/len(arm),
          "Gültige Pläne":rate("valid"),"Ungültig":1-rate("valid") if eligible else None,
          "Erzeugt":rate("generated"),"Aufrufe":sum(r["calls"] for r in arm),"Korrekturen":sum(r["repairs"] for r in arm),
          "Planung (s)":round(sum(r["planning_s"] for r in arm),2),"Export inkl. Prüfung (s)":round(sum(r["render_s"] or 0 for r in arm),2)})
    st.dataframe(table,hide_index=True)
    st.bar_chart(table,x="Methode",y="Erfüllt",color="#00766E",height=180)
    st.caption("Erfüllt zählt alle Anfragen einschließlich korrekter Ablehnungen. Plan- und Exportquoten beziehen sich auf zugelassene Anfragen. Skala 0 bis 1. Gemeinsame Vorprüfung, nur die Besuchsplanung unterscheidet sich. Kosten unbekannt.")
    with st.expander("Einzelergebnisse"):
        st.dataframe([{"Methode":r["method"],"Auftrag":r["request"],"Status":r["status"],"Erfüllt":r["fulfilled"],
          "Szenarien":r.get("scenarios"),"Strukturen":r.get("structures"),"Kombinationen":r.get("combinations"),
          "Ziffern":r.get("codes"),"Token":r.get("tokens"),"Startwert":r["seed"]} for r in rows],hide_index=True)
    st.download_button("Vergleich herunterladen",json.dumps(rows,ensure_ascii=False),file_name="vergleich.json")


def experiments(root):
    evidence.experiments()
    with st.expander("Generierungsmethoden vergleichen"):
        preset=st.selectbox("Versuch",["Kurzvergleich · Kardiologie","Alle zwölf Aufgaben","Drei Durchläufe · Kurzvergleich"])
        available=models()
        if not available:
            st.warning("Kein Live-Vergleich möglich. Ollama starten und ein lokales Modell installieren.")
        else:
            model=st.selectbox("Lokales Modell",available)
            if st.button("Vergleich starten",type="primary"):
                bar=st.progress(0)
                st.session_state.comparison=benchmark.compare(range(12) if preset.startswith("Alle") else [0],
                    [11,23,47] if preset.startswith("Drei") else [42],model,root/"experiments",bar.progress)
                bar.empty()
        result=st.session_state.get("comparison")
        if result or (DEMO/"benchmark.json").exists():
            st.caption("Live-Auswertung" if result else "Gespeichertes Ergebnis · Qwen2.5:3B")
            comparison(json.loads((result or DEMO/"benchmark.json").read_bytes()))
    st.subheader("Frühere Studie mit 600 Rechnungen")
    st.caption("Gespeichertes Ergebnis · Klassifikation der Ziffern aus digitalem PDF-Text. Keine OCR oder vollständige Zeilenextraktion.")
    mode=st.radio("Test",["Bekannte Layouts","Unbekanntes Layout","Unabhängige Dokumente"],horizontal=True)
    if mode.startswith("Unabhängige"):
        st.info("Keine unabhängigen Referenzdaten verfügbar.")
        return
    study=json.loads((BASE/"examples/extraction-study/study-v2.json").read_bytes())["A" if mode.startswith("Bekannte") else "B"]
    st.caption(f"{len(study['test'])} feste Testfälle · drei Startwerte pro Lernverfahren · Katalog ohne Training")
    table=[{"Verfahren":r["method"],"Training":r["n"],"Mikro-F1":r["micro_f1"],"Standardabweichung":r["micro_f1_sd"],
            "Makro-F1":r["macro_f1"],"Exakte Menge":r["exact_code_set"],"F1 bei Eingriffen":r["surgical_micro_f1"]} for r in study["summary"]]
    st.dataframe(table,hide_index=True)
    st.bar_chart(table,x="Verfahren",y="Mikro-F1",color="#07756D",height=230)
    st.download_button("Studie herunterladen",json.dumps(study),file_name="studie.json")
