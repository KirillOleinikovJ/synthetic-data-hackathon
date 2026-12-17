"""Synthetic Data Studio – Streamlit entry point."""
import re
from pathlib import Path
from zipfile import BadZipFile

import streamlit as st
from dotenv import load_dotenv

from invoice_gen.catalog import load_catalog
from invoice_gen.scenarios import load_scenarios
from invoice_gen.llm_client import LLMUnavailable, LLMGenerationError
from invoice_gen.plans import PlanRejected
from invoice_gen.validators import ValidationError
from invoice_gen.request_ui import create
from invoice_gen.line_evaluation_ui import show_line_evaluation, show_history
from ui.analysis import analyse
from ui.special import settings, specialty_options, _zip_run

ROOT = Path(__file__).resolve().parent
PAGES = ["Datensatz erstellen","Datensatz analysieren","Modellbewertung","Einstellungen"]


def main():
    load_dotenv(ROOT/".env")
    st.set_page_config(page_title="Synthetic Data Studio",layout="wide")
    st.html("""<style>
    .stMainBlockContainer {max-width:1220px;padding-top:2.4rem;padding-bottom:4rem}
    .studio {padding:1.55rem 2rem;background:#112f4b;border-radius:14px;color:#fff;
             border-left:6px solid #21b7a5;margin-bottom:.3rem}
    .studio h1 {font-size:clamp(1.7rem,3vw,2.25rem);font-weight:650;letter-spacing:-.03em;color:white;padding:0}
    .studio p {color:#dae9f4;margin:.3rem 0 0}
    [data-testid="stMetric"]{background:#f6fafc;border-radius:12px}
    [data-testid="stMetricValue"]{font-size:1.6rem}
    [data-testid="stBaseButton-primary"]{background:#00766e;border-color:#00766e}
    .st-key-page button{font-weight:600;min-height:44px}
    </style><header class="studio"><h1>Synthetic Data Studio</h1>
    <p>Synthetische medizinische Rechnungsdaten für Training, Test und Evaluation</p></header>""")
    st.session_state.setdefault("page",PAGES[0])
    page=st.segmented_control("Arbeitsbereich",PAGES,key="page",
                              label_visibility="collapsed",width="stretch") or PAGES[0]
    catalog=load_catalog(ROOT/"data/service_catalog.json")
    library=load_scenarios(ROOT/"data/demo_scenarios.json")
    root=ROOT/"output"
    try:
        if page==PAGES[0]:
            create(catalog,library,root)
        elif page==PAGES[1]:
            analyse(root,catalog)
        elif page==PAGES[2]:
            st.subheader("Modellbewertung")
            if st.radio("Bewertung",["Neue Bewertung","Vergleich"],horizontal=True)=="Vergleich":
                show_history(root)
            else:
                show_line_evaluation()
        else:
            settings(catalog,library,root)
    except (LLMUnavailable,LLMGenerationError):
        st.error("Der KI-Anbieter ist nicht erreichbar. Bitte Verbindung, Modell und gegebenenfalls API-Schlüssel prüfen.")
    except (ValueError,TypeError,KeyError,IndexError,PlanRejected,ValidationError,OSError,BadZipFile) as exc:
        message=str(exc)
        if isinstance(exc,(OSError,BadZipFile)):
            message="Datei oder Archiv konnte nicht geöffnet werden. Bitte Speicherort und Dateiformat prüfen."
        elif page==PAGES[3] and st.session_state.get("studio_tool")=="Archiv prüfen":
            message="Bitte das Rechnungsarchiv und den zugehörigen unveränderten Validierungsbericht auswählen."
        elif message.startswith("GEMINI_MODEL"):
            message="Bitte die Gemini-Modellkennung in der lokalen .env prüfen."
        elif len(message)>300 or re.search(r"[\u0400-\u04ff]",message) or not re.search(
            r"Bitte|angefordert|Besuch|Rechnung|ungültig|Die |Der |Alle |Leistungsfolgen|KI-Plan|überarbeiten|ergeben",message
        ):
            message="Eingaben konnten nicht verarbeitet werden. Bitte Dateiformat, Fachrichtungen, Leistungen, Zeitraum und Besuchszahl prüfen."
        st.error(message)


if __name__=="__main__":
    main()
