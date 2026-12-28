"""German dataset assessment. Keep the chosen source across all four views."""

import csv
import json
from hashlib import sha256
from io import StringIO
from pathlib import Path
from zipfile import ZipFile
import streamlit as st
from invoice_gen import analytics
from invoice_gen.assessment import compare, evidence
from invoice_gen.batch_review import audit_batch, write_json
from invoice_gen.diversity import diversity
from ui.analysis import metrics, read_report
from ui.labels import LAYOUTS, case_name, finding
from ui import research

HISTORY = research.BASE / "examples/extraction-study/dataset.zip"
PAGES = ["Übersicht", "Datenvielfalt", "Datenqualität", "Modellevaluation"]
NA = "Nicht verfügbar"


def pct(x):
    return research.percent(x) if x is not None else NA


def path_for(folder):
    return folder if folder.is_file() else folder / "report.json"


@st.cache_data(max_entries=8, show_spinner=False)
def archived(path, stamp):
    with ZipFile(path) as z:
        return json.loads(z.read("report.json"))


def report(folder):
    path = path_for(folder)
    return (archived if folder.is_file() else read_report)(path, path.stat().st_mtime_ns)


@st.cache_data(max_entries=6, show_spinner="Referenzdaten werden ausgewertet …")
def measured(folder, fingerprint):
    return analytics.analyse(folder, report(folder))


def fingerprint(folder):
    p = folder if folder.is_file() else folder / "manifest.jsonl"
    return sha256(p.read_bytes()).hexdigest()


def cache_key(folder):
    audit = folder / "quality.json"
    return (
        fingerprint(folder),
        path_for(folder).stat().st_mtime_ns,
        audit.stat().st_mtime_ns if audit.is_file() else None,
    )


def title(folder):
    if folder == HISTORY:
        return "Benchmark-Datensätze · Historischer Benchmark · 600 Rechnungen"
    if folder == research.DEMO:
        return "Demo-Datensätze · Hochschulbeispiel · 10 Rechnungen"
    group = "Benchmark-Datensätze" if (folder / "benchmark-v2.json").exists() else "Eigene Datensätze"
    return group + " · " + folder.name


def timing(r):
    with st.expander("Technische Informationen"):
        t = r.get("timing") or {}
        seconds = r.get("generation_seconds")
        plan = (r.get("planning") or {}).get("seconds")
        data = {
            "Planung inkl. Vorschauprüfung (s)": plan,
            "Vorbereitung (s)": t.get("prepare_s"),
            "Erzeugung (s)": t.get("generation_s"),
            "Export inkl. Serialisierungsprüfung (s)": t.get("write_s"),
            "Validierung (s)": t.get("validation_s"),
            "Erstellung gesamt ohne Planung (s)": seconds,
            "Dokumente pro Sekunde": r["count"] / seconds if seconds else None,
            "Modellaufrufe": r.get("planning_calls"),
            "Prozesse": t.get("workers"),
            "Archivgröße (MiB)": t["archive_bytes"] / 1048576 if t.get("archive_bytes") else None,
        }
        st.table([{"Messung": k, "Wert": str(round(v, 3)) if v is not None else NA} for k, v in data.items()])


def overview(folder, r, a, q, options):
    rows = compare(r, a)
    checked = [x for x in rows if x["Bewertung"] != "Nicht geprüft"]
    passed = sum(x["Bewertung"] == "Erfüllt" for x in checked)
    findings = list(a["findings"])
    if q.get("errors"):
        findings.insert(
            0,
            dict(
                Stufe="Fehler",
                Feld="Prüfbericht",
                Beobachtung=f"{len(q['errors'])} Befunde",
                Bedeutung="Daten oder Dateien weichen ab.",
                Empfehlung="Unter Datenqualität prüfen.",
            ),
        )
    elif not q.get("evidence"):
        findings.insert(
            0,
            dict(
                Stufe="Nicht geprüft",
                Feld="Prüfnachweise",
                Beobachtung="Einzelnachweise fehlen",
                Bedeutung="Prüfumfang unklar.",
                Empfehlung="Datensatz erneut prüfen.",
            ),
        )
    if checked and passed < len(checked):
        findings.insert(
            0,
            dict(
                Stufe="Fehler",
                Feld="Anforderung",
                Beobachtung="Vorgaben verfehlt",
                Bedeutung="Stichprobe weicht ab.",
                Empfehlung="Soll und Ist unter Datenvielfalt vergleichen.",
            ),
        )
    cov = a["profiles"]
    metrics(
        [
            ("Dokumente", a["n"]),
            ("Geprüfte Vorgaben erfüllt", f"{passed} / {len(checked)}" if checked else "Nicht geprüft"),
            ("Fallprofile", f"{len(cov['used'])} / {len(cov['eligible'])}" if cov else NA),
            ("Leistungsabläufe", a["fields"]["Ablauf"]["distinct"]),
            ("Layouts", a["fields"]["Layout"]["distinct"]),
            ("Auffälligkeiten", len(findings)),
        ]
    )
    st.caption(
        "Nur messbare Vorgaben zählen. Weitere Textwünsche bleiben offen. Technische Prüfungen belegen keine klinische oder statistische Repräsentativität."
    )
    st.subheader("Hinweise zum Datensatz")
    if findings:
        for x in findings[:3]:
            st.markdown(
                f"**{x['Stufe']} · {x['Feld']}**  {x['Beobachtung']}  \n{x['Bedeutung']} {x['Empfehlung']}"
            )
        with st.expander("Alle Hinweise"):
            st.dataframe(findings, hide_index=True)
    else:
        st.info("Keine Hinweise in den ausgewerteten Feldern. Weitere Tests bleiben erforderlich.")
    with st.expander("Für welche Aufgabe eignet sich die Auswahl?"):
        st.write(
            f"**Datumsfelder lesen** · {a['fields']['Rechnungsdatum']['distinct']} verschiedene Rechnungsdaten. Bei einem festen Datum genügt ein konstanter Tipp."
        )
        st.write(
            f"**Positionen trennen** · {a['extras']['Wiederholte Ziffer']} Belege mit wiederholten Ziffern. Exakte Reihenfolge und Mengen getrennt bewerten."
        )
        st.write(
            f"**Layoutwechsel testen** · {a['fields']['Layout']['distinct']} Layouts. Mindestens eines vollständig für den Test zurückhalten."
        )
        st.caption(
            "OCR braucht zusätzlich gerasterte Dokumente. Die Auswertung digitaler PDF-Texte belegt keine Scanqualität."
        )
    others = [x for x in options if x != folder]
    if others:
        with st.expander("Zwei Datensätze vergleichen"):
            other = st.selectbox("Vergleich mit", others, format_func=title)
            if st.button("Vergleich berechnen"):
                b = measured(other, cache_key(other))

                def summary(x):
                    return {
                        "Dokumente": x["n"],
                        "Verschiedene Abläufe": x["fields"]["Ablauf"]["distinct"],
                        "Rechnungsdaten": x["fields"]["Rechnungsdatum"]["distinct"],
                        "Anlässe": x["fields"]["Anlass"]["distinct"],
                        "Häufigste Menge": pct(x["fields"]["Menge"]["share"]),
                        "Häufigster Faktor": pct(x["fields"]["Faktor"]["share"]),
                        "Mit Wochenendtermin": pct(x["extras"]["Wochenendtermine"] / x["n"]),
                    }

                left, right = summary(a), summary(b)
                st.table(
                    [{"Merkmal": k, "Auswahl": str(v), "Vergleich": str(right[k])} for k, v in left.items()]
                )
    timing(r)


def variety(folder, r, a):
    st.subheader("Soll und Ist")
    st.dataframe(compare(r, a), hide_index=True)
    st.caption(
        "Nicht erkannte Wünsche bleiben ungeprüft. Häufigkeiten aus Gewichten dürfen durch Zufall abweichen."
    )
    c = a["codes"]
    if c:
        st.write(f"**{len(c['used'])} von {len(c['eligible'])} zulässigen GOÄ-Ziffern** · {pct(c['share'])}")
        with st.expander("Welche Ziffern und Profile fehlen?"):
            for name, key in [
                ("Zulässig", "eligible"),
                ("Verwendet", "used"),
                ("Fehlend", "missing"),
                ("Ein- bis zweimal", "rare"),
                ("Außerhalb der Auswahl", "extra"),
            ]:
                st.write(name + " · " + (", ".join(c[key]) or "Keine"))
            if a["profiles"]:
                st.write(
                    "Fehlende Profile · " + (", ".join(map(case_name, a["profiles"]["missing"])) or "Keine")
                )
    else:
        st.info("Die historische Planauswahl ist nicht vollständig belegt. Ziffernabdeckung nicht verfügbar.")
    d = diversity(r["invoices"])
    if d:
        st.subheader("Wie oft wiederholen sich Leistungen?")
        metrics(
            [
                ("Leistungssets", d["core"]),
                ("Mit gleichem Set", d["repeated_documents"]),
                ("Weitere gleiche Abläufe", a["n"] - d["ordered"]),
                ("Besuchsmuster", d["shapes"]),
            ]
        )
        st.caption(
            "Sets ignorieren Beratung 1, Abfolge und Wiederholung. Gleiche Sets können trotzdem nützliche Varianten sein."
        )
        cfg = r.get("sampling")
        if isinstance(cfg, dict) and cfg.get("target"):
            share = d["core"] / a["n"]
            display = st.warning if share * 100 < cfg["target"] else st.info
            display(
                f"Verschiedene Sets pro Beleg · {pct(share)} · Ziel {cfg['target']} % (Orientierung). Bei Wiederholungen weitere zulässige Besuchsfolgen wählen."
            )
        with st.expander("Welche Rechnungen ähneln sich?"):
            st.dataframe(
                [
                    {"Ziffern": x["codes"], "Anzahl": x["count"], "Beispiele": x["examples"]}
                    for x in d["common"]
                ],
                hide_index=True,
            )
            st.write(
                f"{d['combinations']} Kombinationen mit Wiederholungen. {a['duplicates']} weitere gleiche Inhalte bei gleichem Layout, Anlass, Ablauf, Material und Beträgen ohne Stammdaten oder Datum."
            )
    v = a["fields"]["Ablauf"]
    st.write(f"Häufigster Ablauf · {pct(v['share'])}   |   Fünf häufigste · {pct(v['top5'])}")
    charts = dict(a["distributions"], GOÄ=a["counts"])
    key = st.selectbox("Verteilung", list(charts))
    label = lambda k: (
        LAYOUTS.get(k, k) if key == "Layout" else case_name(k) if key == "Fallprofil" else str(k)
    )
    st.bar_chart(
        [{"Wert": label(k), "Anzahl": v} for k, v in charts[key].items()],
        x="Wert",
        y="Anzahl",
        horizontal=True,
        height=310,
        color="#00766E",
    )
    with st.expander("Felder und Gleichmäßigkeit der Verteilung"):
        st.caption(
            "0 bedeutet konstant, 1 gleich häufig unter den beobachteten Werten. Selten bedeutet höchstens zwei Beobachtungen. Rechnungstage zählen je Beleg, Leistungsdaten und Beträge je Position. Einfache Standardtipps können bei dominanten Werten gut abschneiden."
        )
        st.dataframe(
            [
                {
                    "Feld": k,
                    "Beobachtet": v["n"],
                    "Verschieden": v["distinct"],
                    "Häufigster Wert": str(v["mode"]),
                    "Anteil": pct(v["share"]),
                    "Fehlend": pct(v["missing"]),
                    "Selten": v["rare"],
                    "Gleichmäßigkeit": v["evenness"],
                    "Minimum": v.get("min"),
                    "Median": v.get("median"),
                    "Maximum": v.get("max"),
                    "Mittelwert": v.get("mean"),
                    "Streuung": v.get("sd"),
                    "25 %": v.get("q25"),
                    "75 %": v.get("q75"),
                }
                for k, v in a["fields"].items()
            ],
            hide_index=True,
        )
        st.caption(
            "Die Diagnostik beschränkt Menge und Untersuchungsfaktor im Projekt auf eins. Höhere Mengen kommen nur aus geeigneten beidseitigen Profilen. Das ist keine allgemeine GOÄ-Vorgabe."
        )
    with st.expander("Komplexität und mögliche Abhängigkeiten"):
        st.table(
            [
                {"Merkmal": k, "Belege": v, "Anteil": pct(v / a["n"]) if v is not None else NA}
                for k, v in dict(a["extras"], Mehrseitig=a["multipage"]).items()
            ]
        )
        st.caption(
            "Korrigiertes Cramérs V von 0 bis 1. Höhere Werte zeigen stärkere Zusammenhänge. Dünn besetzte Tabellen werden ausgelassen. Nummernblock bezeichnet ein Viertel der Exportreihenfolge. Kennungen sind nach sortierter Reihenfolge in Viertel geteilt."
        )
        st.table(
            [
                {"Merkmale": k, "Zusammenhang": str(round(v, 3)) if v is not None else NA}
                for k, v in a["correlations"].items()
            ]
        )
    with st.expander("Vergleich mit externen Häufigkeiten"):
        ref = st.file_uploader(
            "Autorisierte Vergleichszahlen nach Fachrichtung (JSON)",
            type="json",
            help="Nur aggregierte Häufigkeiten je Fachrichtung hochladen.",
        )
        if ref:
            obj = json.loads(ref.getvalue())
            if (
                not isinstance(obj, dict)
                or not all(type(v) == int and v >= 0 for v in obj.values())
                or not sum(obj.values())
            ):
                st.warning("Bitte positive Gesamtzahl und ganzzahlige Häufigkeiten verwenden.")
            else:
                dist = a["distributions"]["Fachrichtung"]
                st.dataframe(
                    [
                        {
                            "Fachrichtung": k,
                            "Referenz": pct(obj.get(k, 0) / sum(obj.values())),
                            "Auswahl": pct(dist.get(k, 0) / a["n"]),
                        }
                        for k in sorted(set(obj) | set(dist))
                    ],
                    hide_index=True,
                )
    research.evidence.review(r["invoices"])


def validation(root, folder, r, q, path, catalog):
    historic = folder == HISTORY
    if st.button("Datensatz erneut prüfen"):
        with st.spinner("Prüfe Dateien und Berechnung …"):
            from invoice_gen.batch_review import audit_historical

            q = audit_historical(folder, r, catalog) if historic else audit_batch(folder, r, catalog)
            write_json(path, q)
    st.caption(
        "Prüfstand · "
        + q.get("at", "Nicht geprüft")
        + " · Prüfungen des gesamten Archivs zählen einmal. Die Einzelprüfung gilt für digitale Originale."
    )
    st.dataframe(evidence(r, q), hide_index=True)
    if q.get("findings"):
        with st.expander("Regeln, Annahmen und Hinweise"):
            st.dataframe(
                [
                    {
                        "Regel": f["rule"],
                        "Stufe": f["severity"],
                        "Feld": f["field"],
                        "Befund": f["message"],
                        "Hinweis": f["resolution"],
                    }
                    for f in q["findings"]
                ],
                hide_index=True,
            )
    if q.get("errors"):
        st.error("Fehler gefunden. Bitte die betroffenen Belege prüfen.")
        st.dataframe(
            [{"Beleg": x["invoice"], "Befund": finding(x["issue"])} for x in q["errors"]], hide_index=True
        )
    elif q.get("checked") == r["count"] and q.get("evidence"):
        st.info(
            "Die ausgeführten technischen Prüfungen ergaben keine Fehler. Klinische Plausibilität und Eignung für das Training bleiben gesondert zu prüfen."
        )
    else:
        st.warning("Einzelnachweise fehlen. Keine vollständige Aussage möglich.")
    st.download_button(
        "Prüfbericht herunterladen", json.dumps(q, ensure_ascii=False), file_name="pruefung.json"
    )
    if historic:
        st.caption(
            "Schreibgeschütztes historisches Archiv. Die frühere Prüfung enthielt keinen Einzelpositionsnachweis."
        )
        return
    with st.expander("PDF und Referenz vergleichen"):
        bad = {e["invoice"] for e in q.get("errors", [])}
        rows = (
            [i for i in r["invoices"] if i["invoice_number"] in bad]
            if st.checkbox("Nur mit Befund", bool(bad))
            else r["invoices"]
        )
        if rows and st.checkbox("Beleg öffnen"):
            item = st.selectbox("Rechnung", rows, format_func=lambda x: x["invoice_number"])
            ident = item["invoice_number"]
            if Path(ident).name != ident:
                return
            left, right = st.columns(2)
            try:
                left.pdf(str(folder / "pairs" / (ident + ".pdf")), height=560)
                right.json(json.loads((folder / "pairs" / (ident + ".json")).read_bytes()), expanded=1)
            except (OSError, ValueError):
                st.warning("Ein Beleg fehlt oder ist nicht lesbar.")


def page(root, catalog):
    options = [research.DEMO, HISTORY, *research.datasets(root)[1:]]
    current = Path(st.session_state.get("current", research.DEMO))
    if st.session_state.get("last_created") != current:
        st.session_state.last_created = current
        st.session_state.assess = current if current in options else research.DEMO
    elif "assess" not in st.session_state and st.session_state.get("assessed") in options:
        st.session_state.assess = st.session_state.assessed
    folder = st.selectbox("Datensatz", options, key="assess", format_func=title)
    st.session_state.assessed = folder
    r = report(folder)
    cfg = r.get("sampling")
    strategy = cfg["strategy"] if isinstance(cfg, dict) else "Frühere Version"
    st.caption(f"{title(folder)} · {strategy} · {r['count']} Dokumente · Startwert {r.get('seed', NA)}")
    section = (
        st.segmented_control("Ansicht", PAGES, default=PAGES[0], key="quality_tab", width="stretch")
        or PAGES[0]
    )
    if section == PAGES[3]:
        return research.evaluation(root, folder, r)
    st.session_state.running = None
    path = root / "example-audits/university.json" if folder == research.DEMO else folder / "quality.json"
    if folder == HISTORY:
        path = root / "example-audits/historical.json"
    q = json.loads(path.read_bytes()) if path.is_file() else r.get("quality") or {}
    if section == PAGES[2]:
        return validation(root, folder, r, q, path, catalog)
    try:
        a = measured(folder, cache_key(folder))
    except (ValueError, OSError, KeyError):
        st.error(
            "Referenzen oder Manifest fehlen oder wurden verändert. Bitte unter Datenqualität erneut prüfen."
        )
        return
    if section == PAGES[0]:
        overview(folder, r, a, q, options)
    else:
        variety(folder, r, a)
    with st.expander("Herkunft und Bericht"):
        st.write(
            f"Erstellt · {r.get('created_at', NA)} · Katalog · {r.get('catalog_version', NA)} · Generator · {r.get('generator_version', r.get('dataset_version', NA))}"
        )
        st.write(
            f"Quelle · {r.get('source', NA)} · Zweck · {r.get('purpose', NA)} · Letzte Prüfung · {q.get('at', 'Nicht geprüft')}"
        )
        st.caption(
            "Synthetische Daten für Extraktionstests. Keine unabhängige Kalibrierung oder klinische Freigabe."
        )
        st.download_button(
            "Analyse als JSON",
            json.dumps(dict(analysis=a, comparison=compare(r, a), checks=evidence(r, q)), ensure_ascii=False),
            file_name="analyse.json",
        )
        summary = {
            "Dokumente": a["n"],
            "Fallprofile": a["fields"]["Fallprofil"]["distinct"],
            "GOÄ-Ziffern": len(a["counts"]),
            "Kataloganteil": a["codes"]["share"] if a["codes"] else None,
            "Layouts": a["fields"]["Layout"]["distinct"],
            "Verschiedene Rechnungsdaten": a["fields"]["Rechnungsdatum"]["distinct"],
            "Häufigste Menge": a["fields"]["Menge"]["share"],
        }
        buf = StringIO()
        csv.writer(buf, delimiter=";").writerows([["Kennzahl", "Wert"], *summary.items()])
        st.download_button("Analyse als CSV", buf.getvalue(), file_name="analyse.csv")
        st.download_button("Kurzbericht als PDF", research.summary_pdf(summary), file_name="qualitaet.pdf")
        if folder == research.DEMO:
            st.download_button(
                "Offline-Beispiel mit PDF und JSON",
                (folder / "invoices.zip").read_bytes,
                file_name="beispiel.zip",
            )
