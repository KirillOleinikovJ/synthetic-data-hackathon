"""Planning constraints shared by the German interface and tests."""
import re
from collections import Counter
from random import Random

from invoice_gen.case_profiles import CaseSelection, case_profiles, choose_cases
from invoice_gen.request_planner import Recipe, materialize, canonical
from invoice_gen.training import training_offerings, quota_stream, _structures
from invoice_gen.training_plan import validate_training_plan

def distribute(count, areas, individual=None):
    if not areas or not 1 <= count <= 10000 or len(set(areas))!=len(areas) or count<len(areas):
        raise ValueError("Bitte mindestens eine Rechnung je gewählter Fachrichtung vorsehen.")
    if individual is not None:
        if set(individual)!=set(areas) or any(type(n)!=int or n<1 for n in individual.values()) or sum(individual.values())!=count:
            raise ValueError(f"Die Einzelmengen ergeben {sum(individual.values())} statt {count} Rechnungen.")
        return individual
    n,extra = divmod(count,len(areas))
    return {area:n+int(i<extra) for i,area in enumerate(areas)}


def requirements(text, registry):
    raw = re.sub(r"(?<=\d)\.(?=\d{3}\b)","",text.casefold())
    raw = re.sub(r"\b(ein|einen|eine|einem|zwei|drei|vier|fünf|sechs|sieben|acht)\b(?=\s+(?:bis|besuch|termin|visite|rechnung))",
                 lambda m:str({"ein":1,"einem":1,"einen":1,"eine":1,"zwei":2,"drei":3,"vier":4,"fünf":5,"sechs":6,"sieben":7,"acht":8}[m[0]]),raw)
    translations = {"cardiology":"kardiologie","ophthalmology":"augenheilkunde","pulmonology":"pneumologie",
                    "ent":"hno","invoices":"rechnungen","invoice":"rechnung","medical":"medizinische",
                    "visits":"besuche","visit":"besuch","follow-up":"kontrolle","repeated":"wiederholte",
                    "multiple":"mehrere","to":"bis","dermatology":"dermatologie","neurology":"neurologie",
                    "radiology":"radiologie","orthopedics":"orthopädie","surgery":"operation","mri":"mrt"}
    raw = re.sub(r"\b[\w-]+\b", lambda m:translations.get(m[0],m[0]),raw)
    dates=re.findall(r"\b\d{4}-\d{2}-\d{2}\b",raw)
    layouts=[k for k,label in {"practice":"praxisrechnung","letter":"arztbrief","compact":"kurzrechnung",
             "ledger":"honoraraufstellung","statement":"leistungsübersicht","timeline":"layout behandlungsverlauf"}.items() if label in raw]
    raw=re.sub(r"\b(einfache|komplexe) rechnungen",r"rechnungen \1",raw)
    total = re.search(r"(\d+)\s+(?:synthetische[nr]? |medizinische[nr]? |ärztliche[nr]? )*rechnung(?:en)?\b",raw)
    names = {name.casefold():name for name in registry}
    names.update({"hno":"Hals-Nasen-Ohrenheilkunde","ophthalmologie":"Augenheilkunde",
                  "lungenheilkunde":"Pneumologie","augenmedizin":"Augenheilkunde"})
    areas,quotas,issues = [],{},[]
    if dates:
        from datetime import date
        try:
            if len(dates)!=2 or not 0<=(date.fromisoformat(dates[1])-date.fromisoformat(dates[0])).days<=180:
                raise ValueError
        except ValueError:
            issues.append("Bitte zwei gültige Datumsangaben im Abstand von höchstens 180 Tagen eingeben.")
    pattern = r"\b(?:hno|[\wäöüß-]+(?:ologie|iatrie|medizin|heilkunde|chirurgie|pädie)|"+ "|".join(map(re.escape,names))+r")\b"
    for m in re.finditer(pattern,raw):
        area = names.get(m[0],canonical(m[0]))
        if area not in registry or not registry[area]["codes"]:
            issues.append("Keine geprüfte Zuordnung für „"+m[0].capitalize()+"“. Bitte eine verfügbare Fachrichtung wählen.")
            continue
        if area not in areas:
            areas.append(area)
        before = re.search(r"(\d+)\s*(?:fällen aus der |für |aus der |mal |× )?$",raw[:m.start()])
        after = re.match(r"\s*[:=]\s*(\d+)",raw[m.end():])
        if before and re.search(r"go(?:ä|ae?)\s*(?:nr\.?|ziffer)?\s*$",raw[:before.start()]):
            before=None
        if before or after:
            if area in quotas:
                issues.append(f"{area} ist mehrfach angegeben. Bitte eine eindeutige Menge angeben.")
            quotas[area]=int((before or after)[1])
    if any(not 1<=n<=10000 for n in quotas.values()) or total and not 1<=int(total[1])<=10000:
        issues.append("Bitte 1 bis 10.000 Rechnungen angeben.")
    if re.search(r"\b(?:hälfte|drittel|ungefähr|circa|etwa)\b|\d+\s*%",raw):
        issues.append("Bitte die Verteilung mit exakten Rechnungszahlen angeben.")
    if "einfach" in raw and "komplex" in raw:
        issues.append("Bitte die gewünschte Komplexität präzisieren.")
    if quotas and set(quotas)!=set(areas):
        issues.append("Bitte alle Einzelmengen angeben oder die gleichmäßige Verteilung wählen.")
    count = int(total[1]) if total else sum(quotas.values()) or None
    if quotas and sum(quotas.values())!=count:
        issues.append("Die Einzelmengen stimmen nicht mit der beschriebenen Gesamtzahl überein.")
    visits = re.search(r"(\d+)\s*(?:(?:bis|–|-)\s*(\d+)\s*)?(?:besuch|termin|visite)",raw)
    repeat = "wiederhol" in raw
    complex_case = bool(re.search(r"komplex|complex|kontroll|mehrere (?:behandlungs)?(?:besuche|termine)", raw))
    mixed=bool(not visits and complex_case and re.search(r"\b(einige|teilweise|some|mixed)\b",raw))
    lo = int(visits[1]) if visits else 2 if repeat or (complex_case and not mixed) else 1
    hi = int(visits[2] or visits[1]) if visits else 1 if "einfach" in raw else None
    if (repeat or complex_case) and hi==1 or not 1<=lo<=8 or hi is not None and not lo<=hi<=8:
        issues.append("Bitte den Besuchsbereich und die gewünschten Wiederholungen prüfen.")
    for word in ("ultrasound","x-ray","dental","dental care","oncology","chemotherapie","dialyse","impfung","biopsie","mrt","ct","röntgen","operation","laboranalyse","ultraschall","sonographie","sonografie","anästhesie"):
        if re.search(r"\b"+word,raw):
            issues.append(f"„{word}“ ist in der diagnostischen KI-Planung nicht freigegeben.")
    codes = []
    for group in re.findall(r"go(?:ä|ae?)\s*[- ]?(?:nr\.?|ziffern?)?\s*(\d+(?:(?:,\s*| und )\d+)*)",raw):
        codes.extend(re.findall(r"\d+",group))
    if re.search(r"\b(?:ecg|ekg|elektrokardiogra\w*)\b",raw):
        if areas and "Kardiologie" not in areas:
            issues.append("Bitte für ein EKG die Kardiologie auswählen.")
        if not areas:
            areas.append("Kardiologie")
    if re.search(r"\b(?:consultations?|beratung(?:en)?)\b",raw) and not re.search(r"\b(?:without|ohne|keine)\b",raw):
        codes.append("1")
    for code in codes:
        if not any(code in registry[a]["codes"] or (code=="1" and registry[a]["status"]=="supported") for a in areas or registry):
            issues.append(f"GOÄ {code} ist für diese Auswahl nicht verfügbar.")
    return dict(dates=dates,layouts=layouts,count=count,areas=areas,quotas=quotas,minimum=lo,maximum=hi,repeat=repeat,
                complex=complex_case,mixed=mixed,diverse=bool(re.search("vielf|vari|unterschied|verschieden",raw)),codes=codes,issues=issues)


def preview(options,catalog,library):
    plan = options["plan"]
    pools = training_offerings(catalog,library)
    profiles = case_profiles(catalog,library,pools)
    maximum = options["max_visits"]
    span = (options["period_end"]-options["period_start"]).days
    if not 0<=span<=180 or maximum>span+1 or not options.get("document_layouts",True):
        raise ValueError("Zeitraum (maximal 180 Tage), Besuchszahl und Layouts prüfen.")
    layouts = plan.layouts if isinstance(plan,Recipe) else options.get("document_layouts")
    if layouts is not None and (not layouts or set(layouts)-{"letter","practice","statement","compact","ledger","timeline"}):
        raise ValueError("Bitte gültige Dokumentlayouts wählen.")
    if not 1<=options["count"]<=10000 or not 1<=maximum<=8 or not 18<=options["age_min"]<=options["age_max"]<=120:
        raise ValueError("Anzahl, Alter oder Besuchszahl liegt außerhalb des zulässigen Bereichs.")
    if "quotas" in options:
        distribute(options["count"],list(options["quotas"]),options["quotas"])
        if set(options["quotas"])-pools.keys() or isinstance(plan,Recipe):
            raise ValueError("Die Verteilung ist mit dem geladenen Plan nicht vereinbar.")
    if isinstance(plan,Recipe):
        _,profiles,stream,pools = materialize(plan,catalog,library)
    else:
        if isinstance(plan,CaseSelection):
            choose_cases(plan.case_ids,profiles,pools,maximum,span,None,"")
        else:
            validate_training_plan(plan,pools,maximum)
        if options.get("quotas"):
            from .strategy import Settings, allocations
            from .training_plan import TrainingPlan
            sampling=options.get("sampling")
            if sampling and sampling!="legacy" and isinstance(plan,TrainingPlan):
                stream=allocations(plan,options["quotas"],options["seed"],Settings.model_validate(sampling))
            else:
                stream = quota_stream(plan,profiles,options["quotas"],options["seed"])
        else:
            from invoice_gen.case_profiles import schedule_cases
            if isinstance(plan,CaseSelection):
                stream = schedule_cases(plan,profiles,options["count"],options["seed"],False)
            else:
                stream = ((*row,None) for row in _structures(plan,Random(options["seed"]),options["count"]))
    sampling=options.get("sampling")
    if isinstance(sampling,dict) and sampling.get("intervention_percent"):
        stream=list(stream)
        slots=[i for i,row in enumerate(stream) if row[0]==catalog.specialty]
        from .strategy import select_slots
        chosen=sorted(select_slots(stream,slots,options["seed"],sampling["intervention_percent"]))
        paths=[p for p in library.scenarios if p.materials and (p.specialty or catalog.specialty)==catalog.specialty]
        for j,i in enumerate(chosen):
            path=paths[j%len(paths)]
            stream[i]=(catalog.specialty,False,tuple(sorted(path.allowed_codes())),path.id)
    summary = {}
    for area,consult,codes,key in stream:
        group = summary.setdefault(area,dict(count=0,codes=set(),patterns=Counter(),repeated=0,multiple=0))
        group["count"] += 1
        group["repeated"] += len(codes)!=len(set(codes))
        group["codes"].update(codes)
        if consult:
            group["codes"].add("1")
        profile = profiles.get(key,{})
        pattern = profile["title"] if profile.get("surgery") else ("1 + " if consult else "")+" → ".join(codes)
        group["multiple"] += len(profile.get("days",codes))>1
        group["patterns"][pattern] += 1
    if sum(g["count"] for g in summary.values()) != options["count"]:
        raise ValueError("Die geplante Anzahl stimmt nicht mit der Anforderung überein.")
    return summary


def verify_intent(info, plan):
    sequences = [tuple(tuple(s.code for s in v.services) for v in p.visits) for p in plan.plans]
    available = {c for sequence in sequences for visit in sequence for c in visit}
    missing = set(info["codes"]) - available
    if missing:
        raise ValueError("Im KI-Plan fehlen angeforderte GOÄ-Ziffern · "+", ".join(sorted(missing)))
    if info["repeat"] and not any(len(set(seq)) < len(seq) for seq in
            ([c for visit in visits for c in visit if c!="1"] for visits in sequences)):
        raise ValueError("Der KI-Plan enthält keine wiederholte Diagnostik. Bitte neu planen.")
    if info["diverse"] and len(sequences)>1 and len(set(sequences))==1:
        raise ValueError("Alle Leistungsfolgen sind identisch. Bitte den Plan überarbeiten.")
