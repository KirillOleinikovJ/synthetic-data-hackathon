import json
from collections import Counter
from pathlib import Path

import streamlit as st

from invoice_gen.batch_review import audit_batch, write_json
from ui.labels import LAYOUTS, case_name, finding


@st.cache_data(max_entries=4,show_spinner=False)
def read_report(path,mtime):
    return json.loads(path.read_bytes())


def metrics(values):
    for i in range(0,len(values),4):
        for col,(label,value) in zip(st.columns(4),values[i:i+4]):
            col.metric(label,value if value is not None else "–",border=True)


def downloads(folder,report,quality):
    if (folder/"variants.zip").exists():
        st.download_button("Dokumentvarianten mit Referenzen herunterladen",(folder/"variants.zip").read_bytes,file_name="varianten.zip")
        st.caption("Das reguläre Archiv enthält die digitalen Originale.")
    cols=st.columns(3)
    cols[0].download_button("Gesamten Datensatz herunterladen",(folder/"invoices.zip").read_bytes,
                            file_name="invoices.zip",on_click="ignore")
    cols[1].download_button("Validierungsbericht herunterladen",lambda:json.dumps({**report,"quality":quality},ensure_ascii=False),
                            file_name="report.json",on_click="ignore")
    def plan_file():
        blob=(folder/"plan.json").read_bytes()
        if report.get("studio_settings"):
            return json.dumps(dict(studio_settings=report["studio_settings"],plan=json.loads(blob)))
        return blob
    cols[2].download_button("Generierungsplan herunterladen",plan_file,file_name="plan.json",on_click="ignore")
    st.download_button("Dateiverzeichnis herunterladen",(folder/"manifest.jsonl").read_bytes,file_name="manifest.jsonl",on_click="ignore")
    if report.get("delivery") in ("pdf","json"):
        name=report["delivery"]+"-only.zip"
        st.download_button("Nur "+report["delivery"].upper()+" herunterladen",(folder/name).read_bytes,file_name=name)


def distribution(cov):
    charts=[("Rechnungen je Fachrichtung",cov["specialties"]),("Häufigkeit der GOÄ-Ziffern",cov["billed_codes"]),
            ("Dokumentlayouts",{LAYOUTS.get(k,k):v for k,v in cov["layouts"].items()}),
            ("Besuche je Rechnung",cov["visits"]),("Leistungen je Rechnung",cov["lines"])]
    if cov.get("combinations"):
        charts.append(("Rechnungen je Struktur · Anzahl der Strukturen",Counter(str(r["count"]) for r in cov["combinations"])))
    for i in range(0,len(charts),2):
        for col,(title,values) in zip(st.columns(2),charts[i:i+2]):
            col.markdown("**"+title+"**")
            col.bar_chart([{"Gruppe":str(k),"Anzahl":n} for k,n in values.items()],x="Gruppe",y="Anzahl",
                          color="#087C78",horizontal=True,height=min(460,130+len(values)*23))
    if cov.get("case_matrix"):
        st.write("**Abdeckung nach Fallprofil**")
        st.dataframe([{"Fachrichtung":r["specialty"],"Profil":case_name(r["case"]),"Rechnungen":r["count"]} for r in cov["case_matrix"]],hide_index=True)
    if cov.get("combinations"):
        st.write("**Abgerechnete Leistungsfolgen**")
        st.dataframe([{"Fachrichtung":r["specialty"],"Besuche":" → ".join(" + ".join(v) for v in r["visits"]),
                       "Anzahl":r["count"]} for r in cov["combinations"]],hide_index=True)


def explorer(folder,rows,quality):
    invalid={e["invoice"] for e in quality.get("errors",[])}
    def status(row):
        if row["invoice_number"] in invalid:
            return "Fehlerhaft"
        if not quality or "—" in invalid or quality.get("checked")!=len(rows):
            return "Offen"
        return "Geprüft"
    filters=[("Fachrichtung",lambda r:r["specialty"]),("Layout",lambda r:LAYOUTS.get(r["layout"],r["layout"])),
             ("Fallprofil",lambda r:case_name(r.get("indication") or r.get("scenario"))),("Besuche",lambda r:len(r.get("service_codes_by_visit") or r.get("primary_codes_by_visit") or [])),
             ("Prüfstatus",status)]
    matches=rows
    for col,(name,get) in zip(st.columns(5),filters):
        value=col.selectbox(name,[None,*sorted(set(map(get,matches)))],format_func=lambda x:"Alle" if x is None else str(x))
        if value is not None:
            matches=[r for r in matches if get(r)==value]
    term=st.text_input("Rechnungsnummer oder GOÄ-Ziffer").strip().casefold()
    if term:
        matches=[r for r in matches if term in r["invoice_number"].casefold() or
                 any(term in v for v in r.get("service_codes_by_visit",[])) or term in (r.get("primary_codes_by_visit") or [])]
    if not matches:
        st.info("Keine Treffer. Bitte die Filter anpassen.")
        return
    page=st.number_input("Seite",1,(len(matches)+49)//50,1) if len(matches)>50 else 1
    item=st.selectbox(f"Rechnung · {len(matches)} Treffer",matches[(page-1)*50:page*50],format_func=lambda r:r["invoice_number"])
    pdf,label=[folder/"pairs"/item["files"][kind] for kind in ("pdf","json")]
    if not pdf.exists() or not label.exists():
        st.error("Die PDF- oder JSON-Datei fehlt. Bitte den Datensatz erneut prüfen.")
        return
    data=json.loads(label.read_bytes())
    left,right=st.columns([5,6])
    if item.get("variant") and st.checkbox("Dokumentvariante anzeigen",True):
        pdf=folder/"variants"/pdf.name
        st.caption(item["variant"]["level"])
    left.pdf(str(pdf),height=590)
    left.download_button("Einzelne Rechnung herunterladen",pdf.read_bytes,file_name=pdf.name)
    right.write("**Referenzdaten · "+str(data["totals"]["gross_eur"]).replace(".",",")+" €**")
    right.dataframe([{"Leistungsdatum":l["service_date"],"GOÄ-Ziffer":l["code"],"Leistungsbeschreibung":l["description"],
                      "Anzahl":l["quantity"],"Steigerungsfaktor":l["factor"],"Einzelbetrag (€)":l["einfachsatz_eur"],
                      "Gesamtbetrag (€)":l["line_total_eur"],"Besuch":l.get("encounter_id","–")} for l in data["line_items"]],hide_index=True)
    right.caption("Einzelbetrag bezeichnet den Einfachsatz vor Anwendung des Faktors.")
    if data["materials"]:
        right.write("**Auslagen**")
        right.dataframe([{"Material":m["description"],"Anzahl":m["quantity"],"Betrag (€)":m["line_total_eur"]} for m in data["materials"]])
    with right.expander("JSON-Referenz anzeigen"):
        st.json(data)
    right.download_button("JSON herunterladen",label.read_bytes,file_name=label.name)


def analyse(root,catalog,quality_view=False):
    folders=[p.parent for p in sorted(root.glob("training-*/report.json"),reverse=True)]
    demo=root.parent/"examples/visit-batch"
    folders.append(demo)
    current=Path(st.session_state.get("current",folders[0]))
    if (current/"report.json").exists() and current not in folders:
        folders.insert(0,current)
    folder=st.selectbox("Datensatz",folders,index=folders.index(current) if current in folders else 0,
                        format_func=lambda p:"Beispieldaten · zwölf Fallprofile" if p==demo else p.name)
    path=folder/"report.json"
    report=read_report(path,path.stat().st_mtime_ns)
    rows=report["invoices"]
    cov=report["coverage"]
    qpath=root/"example-audits/visit-batch.json" if folder==demo else folder/"quality.json"
    quality=json.loads(qpath.read_bytes()) if qpath.is_file() else report.get("quality") or {}
    errors=quality.get("errors",[])
    ids={e["invoice"] for e in errors}
    valid=len(rows)-len(ids) if quality.get("checked")==len(rows) and ids<={r["invoice_number"] for r in rows} else None
    st.subheader("Datensatzübersicht")
    if folder!=demo:
        stamp=folder.name.split("-")[1]
        st.caption(f"Medizinische Rechnungen · {stamp[6:8]}.{stamp[4:6]}.{stamp[:4]}")
    if report.get("request_mode")=="experimental":
        st.warning("Experimentelle Daten · Die Anwendbarkeit der GOÄ ist nicht bestätigt.")
    if valid==len(rows):
        st.info("Letzte technische Prüfung ohne Befund. Wiederholungen unter Qualität & Evaluation → Datenvielfalt prüfen. Die medizinische Plausibilität und Extraktion wurden hier nicht bewertet.")
    elif errors:
        st.error("Der letzte Prüflauf enthält Fehler.")
    else:
        st.info("Keine vollständige Prüfung dokumentiert.")
    shapes={tuple(map(len,r["service_codes_by_visit"])) for r in rows if r.get("service_codes_by_visit")}
    duration=report.get("generation_seconds")
    values=[("Rechnungen",len(rows)),("Ohne technischen Befund",valid),("Technische Prüfung",f"{valid/len(rows):.1%}" if valid is not None else None),
            ("Validierungsfehler",len(errors) if quality else None),("GOÄ-Ziffern",len(cov["billed_codes"])),
            ("Rechnungsstrukturen",cov["unique_structures"]),("Besuchsstrukturen",len(shapes) if shapes else None),
            ("Fachrichtungen",len(cov["specialties"])),("Generierungsdauer",f"{duration:.1f} s" if duration is not None else None),
            ("Mehrseitige Rechnungen",report.get("multipage")),("Archivgröße",f"{(folder/'invoices.zip').stat().st_size/1048576:.2f} MB" if (folder/"invoices.zip").exists() else None)]
    if report.get("planning",{} ) and report["planning"].get("provider")=="Gespeicherter Plan":
        st.caption("Gespeicherter Plan · Bei diesem Lauf wurde kein KI-Modell aufgerufen.")
    if report.get("model"):
        values.append(("KI-Modell",report["model"]))
        if stats:=report.get("planning"):
            values.extend([("Planprüfung" if stats["provider"]=="Gespeicherter Plan" else "Planungsdauer",f"{stats['seconds']:.1f} s"),("Korrekturversuche",stats["corrections"])])
    values.append(("Unterschiedliche PDF-Dateien",len({r["sha256"]["pdf"] for r in rows})
                   if all(r.get("sha256",{}).get("pdf") for r in rows) else None))
    metrics([values[i] for i in (0,1,3,5)])
    with st.expander("Weitere Kennzahlen"):
        st.table([{"Merkmal":k,"Wert":str(v) if v is not None else "Nicht verfügbar"}
                  for i,(k,v) in enumerate(values) if i not in (0,1,2,3,5)])
    st.caption("Die PDF-Anzahl beruht auf den gespeicherten Prüfsummen. Eine Rechnungsstruktur zählt Fachrichtung und Ziffernfolge je Besuch. Eine Besuchsstruktur zählt die Anzahl der Positionen je Besuch. Eigene Rechnungsnummern allein erhöhen die Strukturvielfalt nicht. Fehlende Messwerte sind mit „–“ gekennzeichnet.")
    view="Validierung" if quality_view else st.radio("Ansicht",["Verteilungen","Rechnungen","Validierung","Downloads"],horizontal=True)
    if quality_view and quality:
        st.write("**Umfang der technischen Prüfung**")
        st.caption("Geprüft werden Pflichtfelder, Datumsfolge, Katalog, Beträge, Prüfsummen und Dateizuordnung. Fehler und Einschränkungen stehen im Prüflauf.")
        if all(r.get("line_audit_version")==1 for r in rows):
            st.caption("Die gedruckten Leistungszeilen werden mit den JSON-Referenzen verglichen.")
        else:
            st.warning("Die vollständige gedruckte Zeilenprüfung ist für diesen älteren Lauf nicht belegt.")
    if view=="Verteilungen":
        distribution(cov)
    elif view=="Rechnungen":
        explorer(folder,rows,quality)
    elif view=="Downloads":
        downloads(folder,report,quality)
    else:
        st.caption("Die technische Prüfung umfasst die implementierten Regeln. Eine vollständige medizinische oder rechtliche Prüfung ist damit nicht verbunden.")
        if st.button("Dateien erneut prüfen"):
            with st.spinner("PDF- und JSON-Dateien werden geprüft …"):
                write_json(qpath,audit_batch(folder,report,catalog))
            st.rerun()
        if quality:
            st.write("Letzte Prüfung · "+quality["at"])
            if errors:
                st.dataframe([{"Rechnung":e["invoice"],"Befund":finding(e["issue"])} for e in errors],hide_index=True)
            if quality["warnings"]:
                st.warning(f"{len(quality['warnings'])} Hinweise zur Abdeckung oder zum Prüfumfang")
                st.dataframe({"Hinweis":[finding(w) for w in quality["warnings"]]},hide_index=True)
