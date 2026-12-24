"""Localized display values, including reports from older versions."""
import re
import json
from pathlib import Path
from functools import lru_cache

LAYOUTS = {"letter":"Arztbrief","practice":"Praxisrechnung","statement":"Leistungsübersicht","compact":"Kurzrechnung","ledger":"Honoraraufstellung","timeline":"Behandlungsverlauf"}


@lru_cache(maxsize=1)
def case_names():
    data = Path(__file__).resolve().parents[1]/"data"
    visits = json.loads((data/"diagnostic_visits.json").read_bytes())
    profiles=json.loads((data/"medical_v2.json").read_bytes())
    return {p["id"]:p["label"] for p in visits["cases"]+profiles}


def case_name(key):
    if not key:
        return "Ohne Fallprofil"
    if key.startswith("training-"):
        return "Diagnostik · "+key[9:]
    if key.startswith("ai_"):
        return "KI-Plan · "+key[3:11]
    return case_names().get(key,key)


def finding(value):
    if not re.search(r"[\u0400-\u04ff]",value):
        return value
    match = re.fullmatch(r"(.+): (\d+) [\u0400-\u04ff ]+\.",value)
    if match:
        return f"{case_name(match[1])} · Anzahl der Rechnungen im Datensatz · {match[2]}"
    return "Älterer Prüfbericht. Bitte die Dateien erneut prüfen, um den Befund auf Deutsch zu sehen."
