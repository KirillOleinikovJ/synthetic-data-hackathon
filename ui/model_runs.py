"""Persist reproducible local evaluations, with explicit external opt-in."""

from datetime import datetime, timezone
import hashlib
import json
import os
import shutil
import time
from uuid import uuid4

import streamlit as st
from invoice_gen import batch_extract
from invoice_gen.batch_review import write_json
from invoice_gen.diversity import sample_rows
from invoice_gen.scans import ocr_command
from invoice_gen.training_plan import _ollama_training_planner, gemini_training_planner
from invoice_gen.llm_client import client_from_env
from ui.labels import LAYOUTS, case_name


def compatible(a, b):
    return all(
        k in a and a[k] == b.get(k)
        for k in (
            "fingerprint",
            "ids",
            "extended",
            "variant",
            "tolerance",
            "prompt",
            "ocr",
            "timeout",
            "attempt_limit",
        )
    )


def run_history(root):
    paths = sorted(
        (root / "extractions").glob("*/lauf-*/result.json"), key=lambda f: f.stat().st_mtime_ns, reverse=True
    )
    if len(paths) < 2:
        st.info("Für einen Vergleich mindestens zwei abgeschlossene Läufe speichern.")
        return
    selected = st.multiselect(
        "Zwei Läufe wählen",
        paths,
        max_selections=2,
        format_func=lambda p: (
            p.parent.name[:14] + " · " + datetime.fromtimestamp(p.stat().st_mtime).strftime("%d.%m. %H:%M")
        ),
    )
    if len(selected) == 2:
        pair = [json.loads(p.read_bytes()) for p in selected]
        if not compatible(*pair):
            st.warning(
                "Datensatz, Auswahl, Eingabe oder Prüfumfang weichen ab. Keine direkte Rangfolge möglich."
            )
        st.dataframe(
            [
                {
                    "Datensatz": x["dataset"],
                    "Modell": x["model"] or x["method"],
                    "Anbieter": x["provider"],
                    "Zeitpunkt": x["time"],
                    "Versuche": x["attempted"],
                    "Fehler": x["attempted"] - x["success"],
                    "Richtig": sum(d["correct"] for d in x["details"]),
                    "Sekunden": x["seconds"],
                }
                for x in pair
            ],
            hide_index=True,
        )


def automatic(root, folder, report):
    from ui.research import models, show_score
    from ui.quality import fingerprint

    methods = [
        "PDF-Text · Tabellenregeln",
        "PDF-Text · Sprachmodell",
        "OCR · Tesseract und Sprachmodell",
        "PDF-Text · Tabellenregeln + Sprachmodell",
    ]
    method = st.selectbox("Extraktionsverfahren", methods)
    ocr = method == methods[2]
    hybrid = method == methods[3]
    if ocr and not (ocr_command() and shutil.which("pdftoppm")):
        st.warning("Für OCR bitte Tesseract mit deutschem Sprachpaket und Poppler installieren.")
        return
    st.caption("OCR mit lokaler Texterkennung" if ocr else "Textextraktion aus digitalen PDF-Dokumenten")
    if hybrid:
        st.caption("Das Modell wählt nur die Ziffernspalte. Python liest die Werte der bekannten Tabellen.")
    model = None
    provider = "Tabellenregeln"
    external = False
    if method != methods[0]:
        provider = st.selectbox("Anbieter", ["Ollama", "Gemini", "OpenAI-kompatibel"])
        external = provider != "Ollama"
        if not external:
            available = models()
            if not available:
                st.info("Bitte Ollama starten und ein lokales Modell laden.")
                return
            model = st.selectbox("Lokales Modell", available)
        elif provider == "Gemini":
            secret = (
                st.session_state.get("gemini_key")
                or os.getenv("GEMINI_API_KEY")
                or os.getenv("GOOGLE_API_KEY")
            )
            if not secret:
                st.info("Gemini-Schlüssel in den Einstellungen hinterlegen.")
                return
            model = gemini_training_planner(secret)[1]
        else:
            if not os.getenv("OPENAI_API_KEY") or not os.getenv("OPENAI_MODEL"):
                st.info("OPENAI_API_KEY und OPENAI_MODEL in der lokalen Umgebung setzen.")
                return
            model = os.environ["OPENAI_MODEL"]
    variant = report.get("quality_mode", "Digital") != "Digital" and st.checkbox(
        "Dokumentvarianten verwenden", True
    )
    with st.expander("Stichprobe und Prüfumfang"):
        seed = st.number_input("Startwert der Stichprobe", 0, 2147483647, 42)
        pool = report["invoices"]
        for field, label, fmt in [
            ("specialty", "Fachrichtungen", str),
            ("layout", "Layouts", LAYOUTS.get),
            ("scenario", "Fallprofile", case_name),
        ]:
            choice = st.multiselect(label, sorted({r[field] for r in pool}), format_func=fmt)
            if choice:
                pool = [r for r in pool if r[field] in choice]
        timeout = st.number_input("Zeitlimit pro Modellaufruf in Sekunden", 10, 600, 120)
        tolerance = st.number_input("Betragstoleranz in Euro", 0.0, 10.0, 0.0, step=0.01, format="%.2f")
        extended = bool(
            model
            and not hybrid
            and st.checkbox("Zusätzlich Kopfdaten, Diagnose, Fachrichtung und Auslagen prüfen")
        )
    if not pool:
        st.info("Kein passender Beleg.")
        return
    n = st.number_input("Anzahl der Dokumente", 1, min(200, len(pool)), min(5, len(pool)))
    rows = sample_rows(pool, n, seed)
    config = dict(
        dataset=folder.name,
        fingerprint=fingerprint(folder),
        provider=provider,
        model=model,
        method=method,
        seed=seed,
        ids=[r["invoice_number"] for r in rows],
        variant=variant,
        ocr=ocr,
        extended=extended,
        tolerance=str(tolerance),
        timeout=timeout,
        prompt="extract-v3",
        strategy=report.get("sampling"),
        attempt_limit=2,
    )
    key = hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()[:20]
    state = st.session_state
    if external and not st.checkbox(
        f"Text dieser {n} synthetischen Dokumente an {provider} ({model}) senden. Kosten möglich.",
        key="consent_" + key,
    ):
        state.running = None
        return
    base = root / "extractions" / key
    jobs = sorted(base.glob("lauf-*"), key=lambda p: p.stat().st_mtime_ns, reverse=True)
    job = jobs[0] if jobs else None
    attempts = [json.loads(p.read_bytes()) for p in sorted(job.glob("doc-*.json"))] if job else []
    done = len(attempts)
    if state.get("running") != key:
        state.running = None
    active = state.running == key
    if active and st.button("Evaluation abbrechen"):
        state.running = None
        st.rerun()
    if not active and st.button(
        "Evaluation fortsetzen" if 0 < done < n else "Evaluation starten", type="primary"
    ):
        if not job or done == n:
            job = base / ("lauf-" + uuid4().hex)
            job.mkdir(parents=True)
            attempts = []
            done = 0
        state.running = key
        state.live = job
        active = True
    if active and done < n:
        failed = sum("failure" in a for a in attempts)
        st.progress(
            done / n, text=f"Dokument {done + 1} von {n} · {done} abgeschlossen · {failed} fehlgeschlagen"
        )
        select = None
        if provider == "Ollama":
            select = _ollama_training_planner(model, seed, timeout)[0]
        elif external:
            if provider == "Gemini":
                call = gemini_training_planner(secret, timeout)[0]
            else:
                client = client_from_env()
                client.client = client.client.with_options(timeout=timeout, max_retries=0)
                call = client.select_structured

            def select(*args):
                wait = state.get("next_" + provider, 0) - time.monotonic()
                if wait > 0:
                    time.sleep(wait)
                state["next_" + provider] = time.monotonic() + (4 if provider == "Gemini" else 2)
                select.calls += 1
                return call(*args)

            select.calls = 0
        batch_extract.step(
            folder, rows[done], job / f"doc-{done:04}.json", select, ocr, variant, hybrid, extended
        )
        st.rerun()
    if done:
        state.running = None
        path = job / "result.json"
        if path.is_file():
            result = json.loads(path.read_bytes())
        else:
            score = batch_extract.score(folder, rows, attempts, tolerance=str(tolerance), extended=extended)
            result = {**config, **score, "attempts": attempts, "time": datetime.now(timezone.utc).isoformat()}
            if done == n:
                from invoice_gen.analytics import aligned_baseline

                if score["success"]:
                    result["aligned"] = aligned_baseline(folder, config["ids"], score["details"])
                write_json(path, result)
        st.caption(
            ("Live-Auswertung" if state.get("live") == job and active else "Gespeichertes Ergebnis")
            + f" · {done} von {n} Versuchen"
        )
        show_score(result)
