"""University workflows. Never launch an experiment on page load."""

import json
from pathlib import Path
from uuid import uuid4

import streamlit as st
from invoice_gen import benchmark, batch_extract
from invoice_gen.diversity import outcomes
from invoice_gen.request_planner import installed_models
from invoice_gen.llm_client import LLMUnavailable
from invoice_gen.line_evaluation import FIELDS
from ui import evidence
from ui.analysis import metrics

BASE = Path(__file__).resolve().parents[1]
DEMO = BASE / "examples/university"


def datasets(root):
    return [DEMO, *[p.parent for p in sorted(root.glob("training-*/report.json"), reverse=True)]]


def percent(value):
    return f"{value:.1%}".replace(".", ",") if value is not None else "–"


def summary_pdf(summary):
    from fpdf import FPDF

    pdf = FPDF()
    pdf.add_page()
    pdf.set_fill_color(17, 47, 75)
    pdf.set_text_color(255)
    pdf.set_font("Helvetica", "B", 17)
    pdf.cell(190, 18, "  Synthetic Data Studio   /   Datenqualität", fill=True, new_x="LMARGIN", new_y="NEXT")
    pdf.ln(6)
    pdf.set_text_color(17, 47, 75)
    pdf.set_fill_color(236, 246, 246)
    pdf.set_font("Helvetica", size=11)
    for i, (name, value) in enumerate(summary.items()):
        text = (
            "keine Messung" if value is None else percent(value) if isinstance(value, float) else str(value)
        )
        pdf.cell(132, 10, "  " + name, fill=i % 2 == 0)
        pdf.cell(58, 10, text, fill=i % 2 == 0, new_x="LMARGIN", new_y="NEXT")
    pdf.ln(8)
    pdf.multi_cell(
        180,
        6,
        "Der Kataloganteil bezieht sich auf die Ziffern der geplanten Auswahl. Mengenanteile beziehen sich auf Leistungszeilen. Synthetische Daten ohne klinischen Nachweis.",
    )
    return bytes(pdf.output())


def models():
    try:
        return sorted(installed_models())
    except (LLMUnavailable, ValueError, KeyError):
        return []


def show_score(s):
    n = s["attempted"]
    exact, wrong, failed = outcomes(s)
    st.subheader("Wie viele Belege erfüllen den Prüfumfang?")
    st.caption(
        "Geprüft werden Nummer, Summe und geordnete Leistungszeilen"
        + (
            ", zusätzlich Kopfdaten und Material."
            if s.get("extended")
            else ". Weitere Felder bleiben ungeprüft."
        )
        + " Betragstoleranz · "
        + str(s.get("tolerance", "0"))
        + " EUR"
    )
    metrics(
        [
            ("Vollständig richtig", f"{exact} / {n}"),
            ("Mit Abweichung", wrong),
            ("Nicht auswertbar", failed),
            ("Laufzeit", f"{s['seconds']:.1f} s"),
        ]
    )
    st.write(
        f"**{percent(exact / n)}** aller Versuche stimmen bei Nummer, Summe und allen Leistungszeilen überein. "
        f"{s['success']} von {n} Antworten waren auswertbar."
    )
    if failed:
        st.caption(
            "Fehlgeschlagene Versuche bleiben im Nenner. Die Detailwerte darunter beziehen sich nur auf auswertbare Antworten."
        )
    for name, value in s["failed"].items():
        st.warning(f"{name} · {value}")
    failed_ids = [
        {"Rechnung": a["id"], "Problem": a["failure"]} for a in s.get("attempts", []) if a.get("failure")
    ]
    if failed_ids:
        with st.expander("Nicht auswertbare Rechnungen"):
            st.dataframe(failed_ids, hide_index=True)
    if s.get("attempts"):
        import csv
        from io import StringIO

        buf = StringIO()
        out = csv.writer(buf, delimiter=";")
        out.writerow(["Rechnung", "Status", "Sekunden", "Aufrufe"])
        verdict = {d["id"]: ("Richtig" if d["correct"] else "Abweichung") for d in s["details"]}
        for attempt in s["attempts"]:
            out.writerow(
                [
                    attempt["id"],
                    attempt.get("failure") or verdict.get(attempt["id"]),
                    attempt.get("seconds"),
                    attempt.get("calls"),
                ]
            )
        st.download_button("Versuche als CSV", buf.getvalue(), file_name="versuche.csv")
    if comparison := s.get("aligned"):
        with st.expander("Wie gut ist ein konstanter Tipp?"):
            st.caption(
                f"Häufigster Wert aus {comparison['train']} separaten Belegen. Vergleich auf {comparison['aligned']} zugeordneten Positionen. Fehlende und zusätzliche Zeilen sowie Ausfälle bleiben hier außen vor. Keine Ende-zu-Ende-Messung."
            )
            st.table(
                [
                    {
                        "Feld": "Menge" if x["field"] == "quantity" else "Faktor",
                        "Tipp": x["mode"],
                        "Basis": percent(x["baseline"]),
                        "Verfahren": percent(x["actual"]),
                        "Differenz (Prozentpunkte)": x["delta_pp"],
                        "Makro-Trefferquote": percent(x["macro"]),
                        "Selten": percent(x["rare"]),
                        "Seltene Zeilen": x["rare_n"],
                    }
                    for x in comparison["results"]
                ]
            )
            st.caption(
                "Makro gewichtet jede beobachtete Klasse gleich. Selten bedeutet höchstens zwei Beispiele in der Kalibrierung."
            )
            st.dataframe(
                [
                    {
                        "Feld": "Menge" if x["field"] == "quantity" else "Faktor",
                        "Wert": value,
                        "Trefferquote": percent(rate),
                    }
                    for x in comparison["results"]
                    for value, rate in x["recall"].items()
                ],
                hide_index=True,
            )
    elif "aligned" in s:
        st.caption("Keine getrennte Kalibrierung oder keine zugeordneten Zeilen verfügbar.")
    if not s["success"]:
        st.download_button(
            "Fehlerbericht herunterladen", json.dumps(s, ensure_ascii=False), file_name="fehler.json"
        )
        return
    st.markdown(f"**Detailwerte für {s['success']} auswertbare Antworten**")
    st.table(
        [
            {"Kennzahl": label, "Wert": percent(s[k])}
            for k, label in [
                ("code_precision", "Präzision"),
                ("code_recall", "Trefferquote"),
                ("code_f1", "Mikro-F1"),
                ("sets", "Ziffernmenge exakt"),
                ("exact_lines", "Positionen exakt"),
                ("exact", "Prüfumfang exakt"),
                ("number", "Rechnungsnummer"),
                ("total", "Gesamtbetrag"),
            ]
        ]
    )
    if "multiset" in s:
        st.caption(
            "Ziffern einschließlich Wiederholungen korrekt · "
            + percent(s["multiset"])
            + " · Auch Reihenfolge korrekt · "
            + percent(s["ordered"])
        )
    if s.get("headers"):
        names = [
            "Rechnungsdatum",
            "Zahlungsziel",
            "Name",
            "Geburtsdatum",
            "Anlass",
            "Fachrichtung",
            "Material",
        ]
        st.table(
            [{"Zusatzfeld": name, "Richtig": percent(v)} for name, v in zip(names, s["headers"].values())]
        )
    st.write(
        f"Fehlend · {s['counts']['missing']}   |   Zusätzlich · {s['counts']['extra']}   |   Abweichend · {s['counts']['incorrect']}"
    )
    item = st.selectbox(
        "Rechnung im Vergleich",
        sorted(s["details"], key=lambda d: d["correct"]),
        format_func=lambda d: d["id"] + (" · korrekt" if d["correct"] else " · Fehler"),
    )
    labels = dict(zip(FIELDS, ("Datum", "Ziffer", "Menge", "Faktor", "Betrag")))

    def pair(k, a, b, match):
        return {"Feld": k, "Referenz": str(a), "Modellantwort": str(b), "Abweichung": "✓" if match else "⚠"}

    rows = [
        pair("Nummer", item["id"], item["number"], item["id"] == item["number"]),
        pair(
            "Summe",
            number_value(item["gross"]),
            number_value(item["answer"]),
            abs(number_value(item["gross"]) - number_value(item["answer"]))
            <= number_value(s.get("tolerance", "0")),
        ),
    ]
    for i, line in enumerate(item["rows"], 1):
        for f in FIELDS:
            rows.append(
                pair(
                    f"{i} · {labels[f]}",
                    (line["reference"] or {}).get(f, "–"),
                    (line["prediction"] or {}).get(f, "–"),
                    f not in line["errors"],
                )
            )
    st.dataframe(rows, hide_index=True)
    with st.expander("Feldgenauigkeit und Teilgruppen"):
        st.table([{"Feld": labels[f], "Genauigkeit": percent(v)} for f, v in s["field_accuracy"].items()])
        st.dataframe([{"Gruppe": k, **v} for k, v in s["groups"].items()], hide_index=True)
    st.download_button(
        "Ergebnisse herunterladen",
        json.dumps(s, ensure_ascii=False, default=str),
        file_name="auswertung.json",
    )


def number_value(value):
    return batch_extract.number(value)


def comparison(rows):
    table = []
    for name in ("Regelbasiert", "KI-gestützt"):
        arm = [r for r in rows if r["method"] == name]
        eligible = [r for r in arm if r["status"] != "Eingabe abgelehnt"]
        if not arm:
            continue

        def rate(key):
            return sum(r[key] for r in eligible) / len(eligible) if eligible else None

        table.append(
            {
                "Methode": name,
                "Anfragen": len(arm),
                "Erfüllt": sum(r["fulfilled"] for r in arm) / len(arm),
                "Gültige Pläne": rate("valid"),
                "Ungültig": 1 - rate("valid") if eligible else None,
                "Erzeugt": rate("generated"),
                "Aufrufe": sum(r["calls"] for r in arm),
                "Korrekturen": sum(r["repairs"] for r in arm),
                "Planung (s)": round(sum(r["planning_s"] for r in arm), 2),
                "Export inkl. Prüfung (s)": round(sum(r["render_s"] or 0 for r in arm), 2),
            }
        )
    st.dataframe(table, hide_index=True)
    st.bar_chart(table, x="Methode", y="Erfüllt", color="#00766E", height=180)
    st.caption(
        "Erfüllt zählt alle Anfragen einschließlich korrekter Ablehnungen. Plan- und Exportquoten beziehen sich auf zugelassene Anfragen. Skala 0 bis 1. Gemeinsame Vorprüfung, nur die Besuchsplanung unterscheidet sich. Kosten unbekannt."
    )
    with st.expander("Einzelergebnisse"):
        st.dataframe(
            [
                {
                    "Methode": r["method"],
                    "Auftrag": r["request"],
                    "Status": r["status"],
                    "Erfüllt": r["fulfilled"],
                    "Szenarien": r.get("scenarios"),
                    "Strukturen": r.get("structures"),
                    "Kombinationen": r.get("combinations"),
                    "Ziffern": r.get("codes"),
                    "Rechnungsdaten": r.get("issue_dates"),
                    "Geprüft": r.get("checked"),
                    "Belege/s": r.get("per_second"),
                    "Token": r.get("tokens"),
                    "Startwert": r["seed"],
                }
                for r in rows
            ],
            hide_index=True,
        )
    st.download_button(
        "Vergleich herunterladen", json.dumps(rows, ensure_ascii=False), file_name="vergleich.json"
    )


def experiments(root, training_only=True):
    if not training_only:
        with st.expander("Generierungsmethoden vergleichen"):
            preset = st.selectbox(
                "Versuch",
                ["Kurzvergleich · Kardiologie", "Alle zwölf Aufgaben", "Drei Durchläufe · Kurzvergleich"],
            )
            available = models()
            if not available:
                st.warning("Kein Live-Vergleich möglich. Ollama starten und ein lokales Modell installieren.")
            else:
                model = st.selectbox("Lokales Modell", available)
                if st.button("Vergleich starten", type="primary"):
                    bar = st.progress(0)
                    st.session_state.comparison = benchmark.compare(
                        range(12) if preset.startswith("Alle") else [0],
                        [11, 23, 47] if preset.startswith("Drei") else [42],
                        model,
                        root / "experiments",
                        bar.progress,
                    )
                    bar.empty()
            result = st.session_state.get("comparison")
            if result or (DEMO / "benchmark.json").exists():
                st.caption("Live-Auswertung" if result else "Gespeichertes Ergebnis · Qwen2.5:3B")
                comparison(json.loads((result or DEMO / "benchmark.json").read_bytes()))
        return
    evidence.experiments()
    st.subheader("Frühere Studie mit 600 Rechnungen")
    st.caption(
        "Gespeichertes Ergebnis · Klassifikation der Ziffern aus digitalem PDF-Text. Keine OCR oder vollständige Zeilenextraktion."
    )
    mode = st.radio(
        "Test", ["Bekannte Layouts", "Unbekanntes Layout", "Unabhängige Dokumente"], horizontal=True
    )
    if mode.startswith("Unabhängige"):
        st.info("Keine unabhängigen Referenzdaten verfügbar.")
        return
    study = json.loads((BASE / "examples/extraction-study/study-v2.json").read_bytes())[
        "A" if mode.startswith("Bekannte") else "B"
    ]
    st.caption(
        f"{len(study['test'])} feste Testfälle · drei Startwerte pro Lernverfahren · Katalog ohne Training"
    )
    table = [
        {
            "Verfahren": r["method"],
            "Training": r["n"],
            "Mikro-F1": r["micro_f1"],
            "Standardabweichung": r["micro_f1_sd"],
            "Makro-F1": r["macro_f1"],
            "Exakte Menge": r["exact_code_set"],
            "F1 bei Eingriffen": r["surgical_micro_f1"],
        }
        for r in study["summary"]
    ]
    st.dataframe(table, hide_index=True)
    st.bar_chart(table, x="Verfahren", y="Mikro-F1", color="#07756D", height=230)
    st.download_button("Studie herunterladen", json.dumps(study), file_name="studie.json")


def evaluation(root, folder, report):
    from ui import model_runs
    from ui.quality import HISTORY
    from invoice_gen.analytics import baseline
    from invoice_gen.line_evaluation_ui import show_history, show_line_evaluation
    from ui.platform import score_documents

    task = st.selectbox(
        "Auswertung",
        [
            "Live-Evaluation",
            "Gespeichertes Beispiel",
            "Modellantworten importieren",
            "Trainingsexperiment",
            "Einfache Vergleichswerte",
            "Läufe vergleichen",
            "Generierungsmethoden vergleichen",
            "Weitere Dokumente bewerten",
            "Frühere Positionsbewertungen",
        ],
    )
    if task != "Live-Evaluation":
        st.session_state.running = None
    if task == "Live-Evaluation":
        if folder == HISTORY:
            st.info(
                "Das historische Archiv ist schreibgeschützt. Für eine Live-Evaluation einen exportierten Datensatz oder das Hochschulbeispiel auswählen."
            )
            return
        return model_runs.automatic(root, folder, report)
    if task == "Modellantworten importieren":
        return show_line_evaluation(folder if folder != HISTORY else None)
    if task == "Weitere Dokumente bewerten":
        return score_documents(root)
    if task == "Frühere Positionsbewertungen":
        return show_history(root)
    if task == "Läufe vergleichen":
        return model_runs.run_history(root)
    if task == "Gespeichertes Beispiel":
        st.info(
            "Gespeicherte Demonstration – kein aktueller Modellaufruf. Eigene Beispieldateien unabhängig von der Auswahl oben."
        )
        saved = {
            "Tabellenregeln · 10 PDF": "evaluation.json",
            "Qwen2.5:3B · 5 PDF": "qwen-batch.json",
            "Qwen liest Ziffern · 10 PDF": "hybrid.json",
            "Qwen wählt Spalte · 10 PDF": "columns.json",
            "OCR + Qwen · 1 Scan": "ocr-qwen.json",
            "Qwen · Einzelbeleg": None,
        }
        example = st.radio("Gespeichertes Ergebnis", list(saved), horizontal=True)
        if not saved[example]:
            return show_line_evaluation()
        st.caption("Hochschulbeispiel · Die Tabellenregeln kennen die Studio-Layouts.")
        return show_score(json.loads((DEMO / saved[example]).read_bytes()))
    if task == "Einfache Vergleichswerte":
        st.caption(
            "Startwert 42 · Ein Viertel der unterschiedlichen Ziffernkombinationen im Test. Häufigster Trainingswert bei bekannter Zeilenzuordnung. Kein Lesen von PDF."
        )
        if st.button("Getrennte Stichproben bilden"):
            result = baseline(folder)
            if result:
                st.write(f"{result['train']} Trainingsbelege · {result['test']} Testbelege")
                st.table(result["rows"])
            else:
                st.info("Zu wenige unabhängige Gruppen.")
        return
    if task == "Trainingsexperiment":
        st.caption(
            "Die neue Studie verwendet die Auswahl oben. Gespeicherte Studien darunter haben eigene Datenquellen."
        )
        if folder != HISTORY and st.button("Training starten"):
            try:
                from scripts.evaluate_extraction import experiment

                target = root / "experiments" / ("training-" + uuid4().hex + ".json")
                target.parent.mkdir(exist_ok=True, parents=True)
                with st.spinner("Training mit zurückgehaltener Leistungsübersicht …"):
                    result = experiment(folder, target)
                st.write(
                    f"{result['test_documents']} Testbelege · Mikro-F1 der Katalogsuche {result['catalog_token_baseline']['micro_f1']:.3f}"
                )
                st.table(
                    [
                        {
                            "Variante": label,
                            "Mikro-F1": result["means"][k]["micro_f1"],
                            "Exakte Menge": result["means"][k]["exact_code_set"],
                        }
                        for k, label in [
                            ("small", "Klein"),
                            ("simple_only", "Einfach"),
                            ("augmented", "Gemischt"),
                        ]
                    ]
                )
                st.download_button("Versuch sichern", target.read_bytes(), file_name=target.name)
            except ImportError:
                st.warning("Bitte requirements-evaluation.txt installieren.")
            except ValueError:
                st.warning(
                    "Benötigt werden geprüfte Dateien, das Layout Leistungsübersicht und mindestens 48 unabhängige einfache Trainingsbelege."
                )
        return experiments(root, training_only=True)
    st.caption("Separater Versuch mit festgelegten Testaufträgen, unabhängig von der Datensatzauswahl.")
    return experiments(root, training_only=False)
