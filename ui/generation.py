"""Configuration and cooperative cancellation for large local exports."""

import json
from threading import Event, Thread
from time import perf_counter
import streamlit as st
from invoice_gen.strategy import Settings, NOTE
from invoice_gen.training import run_training_dataset
from ui.labels import LAYOUTS


def settings(strategy, layouts, allow_surgery, count):
    if strategy == "Realitätsnah":
        st.caption(NOTE)
    with st.container():
        st.write("**Kalender, Verteilung und Leistung**")
        weekends = st.multiselect("Weitere Besuchstage", ["Samstag", "Sonntag"])
        holidays = st.text_input("Freie Tage (JJJJ-MM-TT, durch Komma getrennt)")
        gap = st.number_input("Mindestabstand der Termine in Tagen", 1, 30, 1)
        delay = st.slider("Tage bis zur Rechnung", 0, 60, (0, 10))
        deadline = st.slider("Zahlungsfrist in Tagen", 0, 90, (10, 30))
        issue = st.date_input("Festes Rechnungsdatum", value=None)
        due = st.date_input("Festes Zahlungsziel", value=None)
        factors = st.multiselect(
            "Faktoren für frei wählbare Beratungen", ["1.0", "1.8", "2.3"], default=["1.0", "1.8", "2.3"]
        )
        target = (
            st.slider("Ziel für verschiedene Leistungssets (%)", 0, 100, 60)
            if strategy == "Ausgewogen"
            else 0
        )
        surgery = (
            st.slider("Anteil Eingriffsprofile in der Augenheilkunde (%)", 0, 100, 0) if allow_surgery else 0
        )
        if surgery:
            st.caption(
                "Eine Menge über eins ist nur in dafür vorgesehenen beidseitigen Profilen möglich. Der Anteil wird auf ganze Belege gerundet."
            )
        weights = {}
        if strategy == "Realitätsnah":
            file = st.file_uploader(
                "Freigegebene Layout-Häufigkeiten (JSON)",
                type="json",
                help='Nur aggregierte Werte, z. B. {"letter": 30, "practice": 70} bei zwei gewählten Layouts.',
            )
            if file:
                weights = json.loads(file.getvalue())
                if (
                    not isinstance(weights, dict)
                    or not weights
                    or not all(type(v) == int for v in weights.values())
                ):
                    raise ValueError("Bitte ganzzahlige Häufigkeiten pro Layout angeben.")
                st.caption("Layoutgewichte aus Ihrer Datei. Herkunft und Repräsentativität nicht geprüft.")
        quotas = {}
        if st.checkbox("Layoutmengen genau vorgeben"):
            for i, k in enumerate(layouts):
                quotas[k] = st.number_input(
                    LAYOUTS[k],
                    0,
                    count,
                    count // len(layouts) + int(i < count % len(layouts)),
                    key="qty_" + k + str(count),
                )
        speed = st.selectbox("Ausführung", ["Optimiert", "Standard"])
    config = Settings(
        strategy=strategy,
        saturday="Samstag" in weekends,
        sunday="Sonntag" in weekends,
        holidays=[x.strip() for x in holidays.split(",") if x.strip()],
        min_gap=gap,
        delay=delay,
        deadline=deadline,
        issue=issue,
        due=due,
        factors=factors,
        target=target,
        weights=weights,
        layout_counts=quotas,
        intervention_percent=surgery,
    )
    return config.model_dump(mode="json"), 3 if speed == "Optimiert" and count >= 500 else 1


def start(options, catalog, library, root):
    stop = Event()
    n = options["count"]
    job = dict(stop=stop, started=perf_counter(), done=0, n=n)

    def run():
        try:
            result = run_training_dataset(
                **options,
                catalog=catalog,
                library=library,
                output_root=root,
                cancel=stop.is_set,
                progress=lambda i, _: job.update(done=i),
                on_check=lambda i, _: job.update(done=n + i),
            )
            job["result"] = result["run_dir"]
        except Exception as exc:
            job["error"] = (
                str(exc)
                if isinstance(exc, ValueError)
                else "Erstellung fehlgeschlagen. Einstellungen und Speicher prüfen."
            )

    st.session_state.export_job = job
    Thread(target=run, daemon=True).start()


@st.fragment(run_every=1.0)
def monitor():
    job = st.session_state.get("export_job")
    if not job:
        return
    if "result" in job:
        st.session_state.update(completed_export=job["result"], current=job["result"])
        del st.session_state.export_job
        st.rerun()
    if "error" in job:
        st.warning(job["error"])
        if st.button("Zur Konfiguration"):
            del st.session_state.export_job
            st.rerun()
        return
    n = job["n"]
    i = job["done"]
    stage = "Erzeugen" if i < n else "Prüfen"
    elapsed = perf_counter() - job["started"]
    eta = f" · ca. {elapsed * (2 * n - i) / i:.0f} s verbleibend" if i else ""
    st.progress(i / (2 * n), text=f"{stage} · {i if i < n else i - n} von {n}" + eta)
    if st.button("Erstellung abbrechen"):
        job["stop"].set()
