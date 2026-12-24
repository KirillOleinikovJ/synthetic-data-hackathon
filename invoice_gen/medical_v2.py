"""Synthetic indications. Tariff evidence does not establish a clinical diagnosis."""
import json
from functools import lru_cache
from pathlib import Path
from collections import Counter
from decimal import Decimal
from .official_schedule import official_schedule

DATA=Path(__file__).resolve().parents[1]/"data"
EXTENSION={"1201":89,"1202":74,"1227":248,"1241":152,"1244":50}


@lru_cache
def scenarios():
    rows=json.loads((DATA/"medical_v2.json").read_bytes())
    index={(s["lead"],s["repeat"]):s for s in rows}
    if len(index)!=len(rows) or len({s["id"] for s in rows})!=len(rows):
        raise ValueError("Doppelte medizinische Szenarien.")
    return index


def checked_offerings(pools,catalog):
    official=official_schedule()["by_code"]
    for code,points in EXTENSION.items():
        item=catalog.by_code().get(code)
        if item and item.points==official[code]["points"]==points and "Augenheilkunde" in pools:
            pools["Augenheilkunde"][code]=item.description
    for s in scenarios().values():
        if s["specialty"] in pools and (s["lead"] not in pools[s["specialty"]] or
                set(s["follow_up"])-pools[s["specialty"]].keys()):
            raise ValueError("Die Szenariobibliothek passt nicht zum Tarifkatalog.")
    return pools


def match(area,codes):
    entry=scenarios().get((codes[0],codes.count(codes[0])>1)) or scenarios().get((codes[0],False))
    if not entry or entry["specialty"]!=area or set(codes[1:])-set(entry["follow_up"]):
        raise ValueError("Die Ziffernfolge passt nicht zur Fachrichtung.")
    return entry


def findings(invoice,record):
    issues=[]
    def issue(rule,field,message,fix):
        issues.append(dict(rule=rule,severity="Fehler",field=field,message=message,resolution=fix))
    lines=invoice.line_items
    if not lines:
        issue("B01","Leistungen","Keine Leistungsposition vorhanden.","Fallprofil prüfen.")
        return issues
    first=min(l.service_date for l in lines)
    dob=invoice.patient.birth_date
    age=first.year-dob.year-int((first.month,first.day)<(dob.month,dob.day))
    lo,hi=record.get("age_range",[18,120])
    if not lo<=age<=hi:
        issue("A01","Alter","Alter außerhalb der gewählten Grenzen.","Geburtsdatum und ersten Termin prüfen.")
    if invoice.issue_date<max(l.service_date for l in lines):
        issue("D01","Rechnungsdatum","Rechnung vor letzter Leistung.","Leistungszeitraum prüfen.")
    if not record.get("indication"):
        return issues
    exams=[l for l in lines if l.code!="1"]
    try:
        s=match(invoice.provider.specialty,[l.code for l in exams])
        if (s["id"]!=record["indication"] or not s["visits"][0]<=len(exams)<=s["visits"][1]
                or invoice.diagnosis!=s["label"] or age<s["min_age"]):
            raise ValueError
    except (ValueError,IndexError):
        issue("S01","Anlass","Fallprofil und Leistungen widersprechen sich.","Eine passende Ziffernfolge wählen.")
    if len({l.service_date for l in exams})!=len(exams) or len(lines)-len(exams)>1:
        issue("V01","Besuche","Unerlaubte Mehrfachberechnung im Projektprofil.","Pro Tag eine Untersuchung vorsehen.")
    for i,line in enumerate(lines,1):
        if line.quantity!=1 or (line.code!="1" and line.factor!=Decimal(1)):
            issue("F01",f"Zeile {i}","Menge oder Faktor außerhalb des Diagnoseprofils.","Einfachsatz und Menge eins verwenden.")
        if line.code=="1" and (not exams or line.service_date!=min(x.service_date for x in exams)):
            issue("V02",f"Zeile {i}","Beratung außerhalb des ersten Untersuchungstags.","Beratung dem Erstbesuch zuordnen.")
    return issues


def coverage(catalog,library):
    from .training import training_offerings
    from .request_planner import capabilities
    pools=training_offerings(catalog,library)
    regular=set().union(*(set(d) for d in pools.values()))|{"1"}
    surgery=set().union(*(set(s.allowed_codes()) for s in library.scenarios if s.materials))
    extra=set().union(*(set(v["codes"]) for v in capabilities(catalog,library).values() if v["status"]=="partial"))
    schedule=official_schedule()["by_code"]
    priced={s.code for s in catalog.services if s.points and schedule.get(s.code,{}).get("points")==s.points}
    return dict(snapshot=len(schedule),catalog=len(catalog.services),priced=len(priced),
                regular=sorted(regular),surgical=sorted(surgery),experimental=sorted(extra),checked=sorted((regular|surgery)&priced))
