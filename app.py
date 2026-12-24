"""Synthetic Data Studio – Streamlit entry point."""
import re
import pydantic
from pathlib import Path
from zipfile import BadZipFile

import streamlit as st
from dotenv import load_dotenv

from invoice_gen.catalog import load_catalog
from invoice_gen.scenarios import load_scenarios
from invoice_gen.llm_client import LLMUnavailable, LLMGenerationError
from invoice_gen.plans import PlanRejected
from invoice_gen.validators import ValidationError
from ui.platform import home,wizard,workspace,templates
from ui.special import specialty_options, _zip_run

ROOT = Path(__file__).resolve().parent
PAGES = ["Startseite","Datensatz erstellen","Meine Datensätze","Qualität & Evaluation"]


def main():
    load_dotenv(ROOT/".env")
    st.set_page_config(page_title="Synthetic Data Studio",layout="wide")
    st.html("""<style>
    [data-testid="stHeader"] {background:transparent;pointer-events:none}
    [data-testid="stToolbar"] {display:none}
    [data-testid="stStatusWidget"] {pointer-events:auto}
    @media (max-width:620px) {
        .studio {padding:1rem 1.15rem!important}
        .st-key-page button {flex:1 1 46%;min-width:44%}
    }
    .stMainBlockContainer {max-width:1220px;padding-top:1.75rem;padding-bottom:4rem}
    .studio {padding:1.55rem 2rem;background:#112f4b;border-radius:14px;color:#fff;
             border-left:6px solid #21b7a5;margin-bottom:.3rem}
    .studio h1 {font-size:clamp(1.7rem,3vw,2.25rem);font-weight:650;letter-spacing:-.03em;color:white;padding:0}
    .studio p {color:#dae9f4;margin:.3rem 0 0}
    [data-testid="stMetric"]{background:#f6fafc;border-radius:12px}
    [data-testid="stMetricValue"]{font-size:1.6rem}
    [data-testid="stBaseButton-primary"]{background:#00766e;border-color:#00766e}
    .st-key-page button{font-weight:600;min-height:44px}
    </style><header class="studio"><h1>Synthetic Data Studio</h1>
    <p>Synthetische Dokumente für Training, Test und Evaluation</p></header>""")
    st.session_state.setdefault("page",PAGES[0])
    page=st.segmented_control("Arbeitsbereich",PAGES,key="page",
                              label_visibility="collapsed",width="stretch") or PAGES[0]
    catalog=load_catalog(ROOT/"data/service_catalog.json")
    library=load_scenarios(ROOT/"data/demo_scenarios.json")
    root=ROOT/"output"
    if page!=PAGES[3]:
        st.session_state.running=None
    try:
        if page==PAGES[0]:
            home(root,templates(root),catalog,library)
        elif page==PAGES[1]:
            wizard(root,templates(root),catalog,library)
        else:
            workspace(root,catalog,page==PAGES[3],library)
    except pydantic.ValidationError as exc:
        error=exc.errors(include_input=False)[0]
        msg=error["msg"].removeprefix("Value error, ")
        if error["type"]!="value_error" or re.search(r"[\u0400-\u04ff]",msg):
            msg="Bitte Namen, Datentypen, Wertebereiche und Pflichtfelder prüfen."
        st.error(msg)
    except (LLMUnavailable,LLMGenerationError):
        st.error("Der KI-Anbieter ist nicht erreichbar. Bitte Verbindung, Modell und gegebenenfalls API-Schlüssel prüfen.")
    except (ValueError,TypeError,KeyError,IndexError,RecursionError,PlanRejected,ValidationError,OSError,BadZipFile) as exc:
        message=str(exc)
        if isinstance(exc,(OSError,BadZipFile)):
            message="Datei oder Archiv konnte nicht geöffnet werden. Bitte Speicherort und Dateiformat prüfen."
        elif page==PAGES[0] and st.session_state.get("studio_tool")=="Archiv prüfen":
            message="Bitte das Rechnungsarchiv und den zugehörigen unveränderten Validierungsbericht auswählen."
        elif message.startswith("GEMINI_MODEL"):
            message="Bitte die Gemini-Modellkennung in der lokalen .env prüfen."
        elif len(message)>300 or re.search(r"[\u0400-\u04ff]",message) or not re.search(
            r"Keine |Für Bilder|Im KI-Plan|Bitte|angefordert|Besuch|Rechnung|ungültig|Die |Der |Alle |Leistungsfolgen|KI-Plan|überarbeiten|ergeben",message
        ):
            message="Eingaben konnten nicht verarbeitet werden. Bitte Dateiformat, Fachrichtungen, Leistungen, Zeitraum und Besuchszahl prüfen."
        st.error(message)


if __name__=="__main__":
    main()
