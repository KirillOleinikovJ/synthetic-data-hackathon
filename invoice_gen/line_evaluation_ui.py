import json
from pathlib import Path

import streamlit as st
from invoice_gen.batch_review import save_score, score_summary_path, selection_digest

from ui.labels import LAYOUTS, case_name
from invoice_gen.line_evaluation import FIELDS, decode, evaluate

STATUS = {"correct": "Korrekt", "incorrect": "Feldfehler", "missing": "Fehlend", "extra": "Zusätzlich"}
LABELS = dict(zip(FIELDS, ("Datum", "GOÄ", "Anzahl", "Faktor", "Betrag")))
DEMO = Path(__file__).resolve().parents[1] / "examples/line_evaluation"


def show_line_evaluation(selected_folder=None):
    st.subheader("Referenzdaten auswählen")
    st.caption("Eine richtige GOÄ-Ziffer zählt für den F1-Score. Für eine vollständige Position müssen zusätzlich Datum, Anzahl, Faktor und Betrag stimmen. Wiederholungen werden einzeln gezählt.")
    current = st.session_state.get("training_report")
    sources = ["Qwen-Beispiel", "Referenzen hochladen"]
    root = DEMO.parents[1]/"output"
    batches = sorted(root.glob("training-*/report.json"), reverse=True)
    example_report = DEMO.parent/"visit-batch"/"report.json"
    if example_report.is_file():
        batches.append(example_report)
    if batches:
        sources.append("Gespeicherter Datensatz")
    if current:
        sources.append("Letzter Datensatz")
    if selected_folder:
        current=dict(json.loads((selected_folder/"report.json").read_bytes()),run_dir=str(selected_folder))
        sources=["Ausgewählter Datensatz","Referenzen hochladen"]
    source = st.radio("Datenquelle", sources, horizontal=True)
    if source=="Ausgewählter Datensatz":
        source="Letzter Datensatz"
    tolerance = st.number_input("Betragstoleranz in Euro", min_value=0.0, value=0.0, step=0.01, format="%.4f")
    uploaded = None
    batch_name = source
    metadata = {}
    pdfs = {}
    try:
        if source == "Qwen-Beispiel":
            st.info("Gespeicherte Demonstration – kein aktueller Modellaufruf. Ein Dokument.")
            st.info("Gespeichertes Ergebnis · Qwen2.5:3B-Demonstration mit dem Text einer digitalen PDF-Datei. Kein neuer Modellaufruf und keine Texterkennung aus Scans.")
            refs = [decode((DEMO / "invoice.json").read_bytes())]
            ident = refs[0]["invoice_number"]
            pdfs[ident] = str(DEMO / "invoice.pdf")
            metadata[ident] = {"layout": "practice"}
            st.download_button("Beispielvorhersage herunterladen", (DEMO / "prediction.json").read_bytes(),
                               file_name="prediction.json", mime="application/json")
        elif source in {"Letzter Datensatz","Gespeicherter Datensatz"}:
            if source == "Gespeicherter Datensatz":
                path = st.selectbox("Datensatz", batches, format_func=lambda p: p.parent.name)
                current = dict(json.loads(path.read_bytes()), run_dir=str(path.parent))
            batch_name = Path(current["run_dir"]).name
            items = {r["invoice_number"]: r for r in current["invoices"]}
            selected = list(items) if st.checkbox("Alle Rechnungen bewerten",True) else st.multiselect("Rechnungen auswählen", list(items))
            folder = Path(current["run_dir"]) / "pairs"
            refs = selected
            pdfs = {n: str(folder / items[n]["files"]["pdf"]) for n in selected}
            metadata = items
        else:
            files = st.file_uploader("Referenzdateien (JSON)", type="json", accept_multiple_files=True)
            refs = [decode(f.getvalue()) for f in files]
            manifest = st.file_uploader("Dateiverzeichnis mit Layouts (optional)", type="jsonl")
            if manifest:
                for line in manifest.getvalue().splitlines():
                    item = decode(line)
                    if not isinstance(item, dict) or not isinstance(item.get("invoice_number"), str) or not isinstance(item.get("layout"), str):
                        raise ValueError("Dateiverzeichnis ohne Rechnungsnummer oder Layout.")
                    metadata[item["invoice_number"]] = item
        if source != "Qwen-Beispiel":
            uploaded = st.file_uploader("Modellvorhersagen importieren (JSON)",type="json",key="eval_predictions")
        if not refs or (not uploaded and source != "Qwen-Beispiel"):
            st.info("Bitte Referenzen und Vorhersagen auswählen.")
            return
        signature=(source,batch_name,tolerance,uploaded.file_id if uploaded else None,
                   tuple(selected) if pdfs and source!="Qwen-Beispiel" else json.dumps(refs,default=str),
                   manifest.file_id if source=="Referenzen hochladen" and manifest else None)
        if st.button("Bewertung starten",type="primary"):
            st.session_state.eval_signature=signature
        if st.session_state.get("eval_signature")!=signature:
            st.session_state.pop("eval_signature",None)
            return
        if source in {"Letzter Datensatz","Gespeicherter Datensatz"}:
            refs = [decode((folder / items[n]["files"]["json"]).read_bytes()) for n in selected]
        payload = decode(uploaded.getvalue() if uploaded else (DEMO / "prediction.json").read_bytes())
        report = evaluate(refs, payload, str(tolerance), metadata)
    except (ValueError, KeyError, OSError) as exc:
        st.error("Bitte JSON-Struktur, Rechnungsnummern und Pflichtfelder der Positionen prüfen.")
        return
    st.subheader("Ergebnisse analysieren")
    columns = st.columns(3)
    for col, field, label in zip(columns, ("code_f1", "exact_lines", "exact_invoices"),
                                 ("F1-Score der GOÄ-Ziffern", "Vollständig korrekte Positionen", "Alle Leistungszeilen korrekt")):
        value = report[field]
        col.metric(label, "—" if value is None else f"{value:.1%}")
    st.caption("Fehlende und zusätzliche Positionen zählen als Feldfehler. Die Toleranz gilt nur für den Betrag.")
    st.write("**Feldgenauigkeit**")
    st.table([{"Feld": LABELS[k], "Genauigkeit": f"{v:.1%}", "Fehler": report["field_errors"][k]}
              for k,v in report["field_accuracy"].items()])
    st.write(" · ".join(f"{STATUS[k]}: {v}" for k,v in report["counts"].items()))
    precision = report["code_precision"]
    st.caption(f"Precision: {precision:.1%}" if precision is not None else "Precision: —")
    st.caption(f"Recall: {report['code_recall']:.1%}")
    rows = report["rows"]
    field_filter = st.multiselect("Fehler nach Feld", FIELDS, format_func=LABELS.get)
    if field_filter:
        rows = [r for r in rows if set(field_filter).intersection(r["errors"])]
    filters = st.columns(4)
    for col, field, label in zip(filters, ("layout","specialty","scenario","status"), ("Layout","Fachrichtung","Fallprofil","Ergebnis")):
        options = sorted({r[field] for r in rows})
        selected = col.multiselect(label, options, format_func=case_name if field=="scenario" else lambda x: STATUS.get(x,LAYOUTS.get(x,x)))
        if selected:
            rows = [r for r in rows if r[field] in selected]
    if rows:
        ident = st.selectbox("Rechnung", sorted({r["invoice_number"] for r in rows}))
        left, right = st.columns([1, 1])
        pdf = pdfs.get(ident)
        if pdf is None:
            pdf = left.file_uploader(f"PDF für {ident} (optional)", type="pdf", key=f"eval_pdf_{ident}")
        if pdf:
            left.pdf(pdf, height=550)
        visible = []
        for r in rows:
            if r["invoice_number"] != ident:
                continue
            row = {"Status": STATUS[r["status"]], "Referenzzeile": r["ref_index"], "Modellzeile": r["pred_index"]}
            for f in FIELDS:
                a = (r["reference"] or {}).get(f, "—")
                b = (r["prediction"] or {}).get(f, "—")
                row[LABELS[f]] = f"{'✗' if f in r['errors'] else '✓'} {a} → {b}"
            visible.append(row)
        with right.expander("JSON-Referenz"):
            st.json(json.dumps(next(ref for ref in refs if ref["invoice_number"]==ident), ensure_ascii=False, default=str))
        docs = payload.get("invoices",[payload])
        with right.expander("Modellantwort"):
            doc = next((d for d in docs if d["invoice_number"]==ident), None)
            if doc is None:
                st.write("Die Rechnung fehlt in der Vorhersage.")
            else:
                st.json(json.dumps(doc, ensure_ascii=False, default=str))
        right.caption("Referenz → Vorhersage")
        right.dataframe(visible, hide_index=True)
    errors = [r for r in rows if r["status"] != "correct"]
    st.download_button(f"Gefilterte Fehler herunterladen ({len(errors)})", json.dumps(errors, ensure_ascii=False, default=str),
                       file_name="line-errors.json", mime="application/json")
    if errors:
        from collections import Counter
        counts = Counter((row["specialty"],row["scenario"],field) for row in errors for field in row["errors"])
        st.dataframe([{"Fachrichtung":area,"Fallprofil":case_name(case),"Feld":LABELS[field],"Fehler":n}
                      for (area,case,field),n in counts.most_common()], hide_index=True)
    model = st.text_input("Modellname", value="Qwen2.5:3B" if source=="Qwen-Beispiel" and not uploaded else "")
    if st.button("Bewertung speichern", disabled=not model.strip()):
        path = save_score(root, model, batch_name, refs, metadata, report)
        st.success(f"Bewertung gespeichert · {path.stem}")
    export = {**report, "cohort": selection_digest(refs,metadata), "batch": batch_name, "model": model.strip()}
    st.download_button("Bewertung herunterladen", json.dumps(export, ensure_ascii=False, indent=2, default=str),
                       file_name="line-evaluation.json", mime="application/json")

def show_history(root):
    st.subheader("Bewertungen vergleichen")
    paths = sorted((root/"evaluations").glob("*.json"), reverse=True)
    if not paths:
        st.info("Speichern Sie zuerst eine Bewertung, um Läufe zu vergleichen.")
        return
    runs = {p.stem: json.loads(score_summary_path(p).read_bytes()) for p in paths}
    same = st.checkbox("Nur identische Stichproben und Einstellungen", value=True)
    options = list(runs)
    if same:
        base = runs[st.selectbox("Vergleichsbasis", options, format_func=lambda k: f"{runs[k]['model']} · {k}")]
        options = [k for k,r in runs.items() if r["cohort"]==base["cohort"] and r["parameters"]==base["parameters"]]
    selected = st.multiselect("Bewertungsläufe", options, default=options[:3], format_func=lambda k:f"{runs[k]['model']} · {k}")
    st.dataframe([{"Modell":r["model"],"Datensatz":"Qwen-Beispiel" if "Qwen" in r["batch"] else r["batch"],"Zeitpunkt (UTC)":r["at"],"Rechnungen":r["invoice_count"],
                   "F1-Score":r["code_f1"], "Korrekte Positionen":r["exact_lines"],"Korrekte Rechnungen":r["exact_invoices"],
                   "Toleranz (€)":r["parameters"]["amount_tolerance_eur"]}
                  for k in selected for r in [runs[k]]], hide_index=True)
    st.dataframe([{"Lauf":k, "Modell":runs[k]["model"], **{LABELS[f]:v for f,v in runs[k]["field_accuracy"].items()}}
                  for k in selected], hide_index=True)
    st.write("**Ergebnisse nach Fallprofil**")
    st.dataframe([{"Lauf":k,"Modell":runs[k]["model"],"Fallprofil":case_name(name),
                   **{STATUS[s]:counts.get(s,0) for s in STATUS}}
                  for k in selected for name,counts in runs[k]["breakdown"]["scenario"].items()], hide_index=True)
