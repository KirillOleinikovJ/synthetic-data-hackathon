"""Generate diverse, labelled PDF/JSON pairs in one transactional run."""

from __future__ import annotations

import hashlib
import re
from time import perf_counter
import json
from collections import Counter
from dataclasses import replace
from invoice_gen.batch_review import audit_batch, expected_lines, printed_lines
from io import BytesIO
from pypdf import PdfReader
from invoice_gen.case_profiles import CaseSelection, case_profiles, choose_cases, schedule_cases
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo
from faker import Faker

from invoice_gen.assemble import assemble_invoice
from invoice_gen.catalog import ServiceCatalog
from invoice_gen.render_jobs import render_ordered
from .strategy import Settings, offsets as schedule_offsets, allocations, eligible
from invoice_gen.export_pdf import ALL_LAYOUTS, TRAINING_LAYOUTS
from invoice_gen.models import Invoice
from invoice_gen.medical_v2 import checked_offerings, match, scenarios as indication_library
from invoice_gen.official_schedule import check_official_positions, official_schedule
from invoice_gen.plans import CasePlan, TreatmentEvent
from invoice_gen.request_planner import Recipe, materialize
from invoice_gen.rule_based import rule_based_plan
from invoice_gen.scenarios import DemoScenario, EventChoice, EventStep, ScenarioLibrary
from invoice_gen.training_plan import (
    MAX_TRAINING_INVOICES, MAX_VISITS, PLAN_VERSION, TrainingPlan,
    offline_training_plan, request_training_plan, validate_training_plan,
)
from invoice_gen.validators import ValidationError


def training_offerings(catalog: ServiceCatalog, library: ScenarioLibrary) -> dict[str, dict[str, str]]:
    services = catalog.by_code()
    references = official_schedule()["by_code"]
    offerings: dict[str, dict[str, str]] = {}
    for profile in library.scenarios:
        if not profile.diagnostic or not profile.specialty:
            continue
        for code in profile.one_of_codes:
            service = services.get(code)
            reference = references.get(code)
            if service and reference and service.points is not None and reference["points"] == service.points:
                offerings.setdefault(profile.specialty, {})[code] = service.description
    return checked_offerings(offerings,catalog)


def _structures(plan: TrainingPlan, rng: Random, count: int):
    seen = set()
    emitted = []
    active = [(pool, pool.sequences(rng)) for pool in plan.pools]
    rng.shuffle(active)
    while active:
        remaining = []
        for pool, stream in active:
            for codes in stream:
                key = (pool.specialty, pool.consultation, codes)
                if key in seen:
                    continue
                seen.add(key)
                emitted.append(key)
                yield key
                if len(emitted) == count:
                    return
                remaining.append((pool, stream))
                break
        active = remaining
    rng.shuffle(emitted)
    for index in range(count - len(emitted)):
        yield emitted[index % len(emitted)]


def _balanced_structures(plan, rng, count):
    groups = sorted({pool.specialty for pool in plan.pools})
    rng.shuffle(groups)
    streams = []
    for index, name in enumerate(groups):
        quota = count // len(groups) + int(index < count % len(groups))
        if quota:
            subplan = TrainingPlan(pools=[pool for pool in plan.pools if pool.specialty == name])
            streams.append(iter(_structures(subplan, Random(rng.getrandbits(64)), quota)))
    for _ in range((count + len(groups) - 1) // len(groups)):
        for stream in streams:
            if (item := next(stream, None)) is not None:
                yield item


def quota_stream(plan,profiles,quotas,seed):
    """Use the same deterministic stream for preview and export."""
    for offset,(area,count) in enumerate(quotas.items()):
        if isinstance(plan,CaseSelection):
            keys = [k for k in plan.case_ids if profiles[k]["specialty"] == area]
            if not keys:
                raise ValueError(f"{area}: Bitte mindestens ein passendes Fallprofil auswählen.")
            yield from schedule_cases(CaseSelection(case_ids=keys),profiles,count,seed+offset,False)
        else:
            pools = [p for p in plan.pools if p.specialty == area]
            if not pools:
                raise ValueError(f"{area}: Keine passenden Besuchsfolgen vorhanden.")
            for spec,consult,codes in _structures(TrainingPlan(pools=pools),Random(seed+offset),count):
                yield spec,consult,codes,None


def _composition_scenario(specialty: str, codes: dict[str, str]) -> DemoScenario:
    allowed = (*codes, "1")
    return DemoScenario(
        id=f"training-{specialty}", diagnosis_id="training-diagnostics",
        label="Ambulante Diagnostik", specialty=specialty,
        allowed_laterality=("not_applicable",), min_period_days=0,
        required_codes=(), one_of_codes=(), optional_codes=allowed,
        allows_suture_removal=False, allows_dressing=False, bilateral_quantity_codes=(),
        forbidden_same_day=(), materials=(), roles={**dict.fromkeys(codes, "exam"), "1": "consult"},
        factors={**dict.fromkeys(codes, (Decimal("1.0"), Decimal("1.0"))),
                 "1": (Decimal("1.0"), Decimal("2.3"))},
        note="One approved diagnostic procedure per encounter on distinct service dates.",
        event_steps=(EventStep(choices=tuple(EventChoice(code=code, day=0) for code in allowed)),),
    )


def _compose(scenario, codes, consultation, start, end, rng, catalog, age_min, age_max, fake, days=None, visits=None, calendar=None,policy=None):
    if policy:
        offsets=schedule_offsets(days,calendar,rng,len(codes))
    elif days is not None:
        shift = rng.randrange((end-start).days - max(days) + 1)
        offsets = [day + shift for day in days]
    else:
        offsets = sorted(rng.sample(range((end - start).days + 1), len(codes)))
    events = [TreatmentEvent(day_offset=day, encounter_id=f"V{slot}", code=code)
              for slot, (day, code) in enumerate(zip(offsets, codes), start=1)]
    if visits:
        events = [TreatmentEvent(day_offset=day, encounter_id=f"V{slot}", code=line["code"],
                                 factor=Decimal(line["factor"]))
                  for slot,(day,visit) in enumerate(zip(offsets,visits),1) for line in visit["services"]]
    elif consultation:
        events.append(TreatmentEvent(day_offset=offsets[0], encounter_id="V1", code="1",
                                     factor=Decimal(rng.choice(policy.factors if policy else ("1.0","1.8","2.3")))))
    plan = CasePlan(
        diagnosis_id=scenario.diagnosis_id, laterality="not_applicable",
        case_summary="Synthetische Leistungsaufstellung zur Dokumentextraktion.", events=events,
    )
    invoice = assemble_invoice(plan, scenario, catalog, period_start=start, period_end=end,
                               age_min=age_min, age_max=age_max, seed=rng.getrandbits(64),
                               stable_ids=True, mode="training", fake=fake)
    if errors := check_official_positions(invoice):
        raise ValidationError(errors)
    return invoice.model_copy(update={"notes": "Synthetisches Trainingsdokument."})


def run_training_dataset(
    *, count: int, period_start: date, period_end: date, seed: int,
    catalog: ServiceCatalog, library: ScenarioLibrary, output_root: Path,
    specialties: list[str] | None = None, max_visits: int = 5, age_min: int = 18, age_max: int = 90,
    request: str = "", select=None, model_name: str | None = None, plan: TrainingPlan | CaseSelection | Recipe | None = None,
    progress=None, balance_specialties=False, complex_visits=False, case_ids=None, document_layouts=None,
    quotas=None, planning_stats=None, preview_limit=0, quality_mode="Digital", workers=1, cancel=None, on_check=None, sampling=None, requirements=None, purpose="Eigene Datensätze",
) -> dict:
    from .scans import degrade
    samples = []
    if not 0 <= preview_limit <= 20:
        raise ValueError("Bitte höchstens 20 Vorschauen anfordern.")
    started = perf_counter()
    dynamic = isinstance(plan, Recipe)
    if dynamic:
        if select or case_ids is not None or complex_visits or document_layouts is not None or specialties is not None:
            raise ValueError("Для повтора используйте сохранённые настройки плана.")
        count,seed,max_visits = plan.brief.total,plan.seed,plan.brief.max_visits
        period_start,period_end = plan.start,plan.end
        age_min,age_max,balance_specialties = plan.ages[0],plan.ages[1],False
        document_layouts = plan.layouts
    if not 1 <= count <= MAX_TRAINING_INVOICES:
        raise ValueError(f"Training dataset size must be 1–{MAX_TRAINING_INVOICES} invoices.")
    if not 18 <= age_min <= age_max <= 120:
        raise ValueError("Training patient ages must be within 18–120.")
    span = (period_end - period_start).days
    if not 0 <= span <= 180 or not 1 <= max_visits <= MAX_VISITS:
        raise ValueError("Choose a period of 0–180 days and a maximum of 1–8 visits.")
    max_visits = min(max_visits, span + 1)
    policy=None if sampling=="legacy" else Settings.model_validate(sampling or {})
    calendar=policy.calendar(period_start,period_end) if policy else None
    offerings = training_offerings(catalog, library)
    profiles = case_profiles(catalog, library, offerings)
    if specialties is not None:
        if not specialties or set(specialties) - offerings.keys():
            raise ValueError("Select at least one supported training specialty.")
        offerings = {name: codes for name, codes in offerings.items() if name in specialties}
    if not offerings:
        raise ValueError("No priced diagnostic services match the tariff snapshot.")
    pathways = [profile for profile in library.scenarios if profile.materials
                and (profile.specialty or catalog.specialty) in offerings]
    if complex_visits and (not pathways or select is not None or plan is not None):
        raise ValueError("Complex visits require rule-based planning and ophthalmology.")
    if complex_visits and span < max(profile.min_period_days for profile in pathways):
        raise ValueError("Complex visits require a service period of at least 21 days.")
    if plan is not None and select is not None:
        raise ValueError("Choose either a saved training plan or live planning.")
    if request.strip() and select is None and plan is None:
        raise ValueError("A free-text request requires AI planning.")

    attempts = 0
    saved = plan is not None
    if isinstance(plan, CaseSelection):
        if case_ids is not None and set(plan.case_ids) - set(case_ids):
            raise ValueError("Saved plan contains an unselected case.")
        case_ids = plan.case_ids
    if dynamic:
        catalog,profiles,stream,offerings = materialize(plan,catalog,library)
        case_ids = list(profiles)
    elif case_ids is not None:
        if complex_visits or isinstance(plan, TrainingPlan):
            raise ValueError("Choose one planning mode.")
        plan, attempts = choose_cases(case_ids, profiles, offerings, max_visits, span, select, request)
        stream = schedule_cases(plan, profiles, count, seed, balance_specialties)
    else:
        if select is not None:
            plan, attempts = request_training_plan(select, request, offerings, count, max_visits)
        if plan is None:
            plan = offline_training_plan(offerings, max_visits)
        validate_training_plan(plan, offerings, max_visits)
        structures = _balanced_structures if balance_specialties else _structures
        stream = ((a,b,c,None) for a,b,c in structures(plan, Random(seed), count))
    if quotas is not None:
        if (dynamic or complex_visits or sum(quotas.values())!=count or set(quotas)-offerings.keys()
                or any(type(n) is not int or n<1 for n in quotas.values())):
            raise ValueError("Die Verteilung muss genau der Rechnungsanzahl entsprechen.")
        stream = (allocations(plan,quotas,seed,policy) if policy and isinstance(plan,TrainingPlan)
                  else quota_stream(plan,profiles,quotas,seed))
    elif policy and not dynamic and not case_ids and not complex_visits and isinstance(plan,TrainingPlan):
        from .studio import distribute
        areas=list(dict.fromkeys(p.specialty for p in plan.pools))
        if count>=len(areas) and not attempts and (count>=50 or policy.strategy!="Ausgewogen"):
            stream=allocations(plan,distribute(count,areas),seed,policy)
    if policy and (case_ids or dynamic):
        stream=list(stream)
        Random(seed+321).shuffle(stream)
    choices=eligible(plan,profiles,quotas or offerings,library)
    surgical_slots=set()
    if policy and policy.intervention_percent:
        if dynamic or case_ids or complex_visits or not quotas or catalog.specialty not in quotas or max_visits<5 or span<21 or not pathways:
            raise ValueError("Für Eingriffe Augenheilkunde, fünf Termine und mindestens 21 Tage vorsehen.")
        stream=list(stream)
        slots=[i for i,item in enumerate(stream) if item[0]==catalog.specialty]
        from .strategy import select_slots
        surgical_slots=select_slots(stream,slots,seed,policy.intervention_percent)
        if len(slots)==len(surgical_slots):
            choices=eligible(plan,profiles,set(quotas)-{catalog.specialty},library)
    if complex_visits or surgical_slots:
        choices["codes"]=sorted(set(choices["codes"]).union(*(p.allowed_codes() for p in pathways)))
        choices["profiles"]+=[p.id for p in pathways]
    source = "ai" if attempts else "saved" if saved else "rule-based"
    scenarios = {name: _composition_scenario(name, codes) for name, codes in offerings.items()}
    fake = Faker("de_DE")
    invoice_rng = Random(seed ^ 0xD6E8FEB86659FD93)
    layout_rng = Random(seed ^ 0xA0761D6478BD642F)
    layouts = list(TRAINING_LAYOUTS if document_layouts is None else dict.fromkeys(document_layouts))
    if not layouts or set(layouts) - set(ALL_LAYOUTS):
        raise ValueError('Выберите поддерживаемые макеты.')
    layout_order=policy.layouts(layouts,count,layout_rng) if policy else None
    case_counts = Counter()
    layout_counts, visit_counts, line_counts, code_counts = Counter(), Counter(), Counter(), Counter()
    specialty_counts, structure_counts, composition_counts, table_counts = Counter(), Counter(), Counter(), Counter()
    plan_identity = plan.model_dump(mode="json",exclude={"history","delivery","ages","layouts"}) if dynamic else plan.model_dump(mode="json")
    namespace = hashlib.sha256(json.dumps([
        *([policy.model_dump(mode="json")] if policy else []),
        PLAN_VERSION, seed, period_start.isoformat(), period_end.isoformat(), count,
        age_min, age_max, library.catalog_version, plan_identity,
        *([layouts] if document_layouts is not None else []),
        *([list(quotas.items())] if quotas else []),
        *(["balanced"] if balance_specialties else []),
        *(["complex-visits-v1"] if complex_visits else []),
    ], sort_keys=True).encode()).hexdigest()[:10].upper()
    numbers=list(range(1,count+1))
    if policy:
        Random(seed+2029).shuffle(numbers)
    invoice_files = []
    multipage = 0
    output_root.mkdir(parents=True, exist_ok=True)
    run_dir = output_root / f"training-{datetime.now():%Y%m%d-%H%M%S}-{uuid4().hex[:8]}"
    with TemporaryDirectory(dir=output_root, prefix=".training-") as temp:
        staged = Path(temp) / "dataset"
        staged.mkdir()
        pairs = staged / "pairs"
        pairs.mkdir()
        if quality_mode!="Digital":
            (staged/"variants").mkdir()
        with ZipFile(staged / "invoices.zip", "w", ZIP_DEFLATED) as archive, (
            staged / "manifest.jsonl"
        ).open("w", encoding="utf-8", newline="\n") as manifest:
            eligible_index = 0
            complex_count = 0
            timing=Counter()
            def documents():
                nonlocal eligible_index,complex_count,invoice_rng
                for index, (specialty, consultation, codes, case_id) in enumerate(stream):
                    position = index % len(layouts)
                    if not policy and position == 0:
                        layout_rng.shuffle(layouts)
                    layout = layout_order[index] if policy else layouts[position]
                    if policy:
                        invoice_rng=Random((seed<<32)+index+0xDC412)
                    profile = profiles.get(case_id, {})
                    use_pathway = profile.get('surgery', False) or index in surgical_slots
                    if complex_visits and specialty == catalog.specialty:
                        use_pathway = eligible_index % 2 == 0
                        eligible_index += 1
                    indication=None
                    if use_pathway:
                        pathway = library.by_id(case_id) if case_id else pathways[complex_count % len(pathways)]
                        case = rule_based_plan(pathway, invoice_rng, variation=case_counts[case_id] if case_id else complex_count // len(pathways))
                        case = case.model_copy(update={"materials": list(dict.fromkeys(case.materials))})
                        if len({event.day_offset for event in case.events}) > max_visits:
                            raise ValueError("Increase maximum visits to fit the selected surgical pathway.")
                        if policy:
                            days=sorted({e.day_offset for e in case.events})
                            mapped=schedule_offsets(days,calendar,invoice_rng,len(days))
                            dates=dict(zip(days,mapped))
                            case=case.model_copy(update={"events":[e.model_copy(update={"day_offset":dates[e.day_offset]}) for e in case.events]})
                        invoice = assemble_invoice(case, pathway, catalog, period_start=period_start,
                            period_end=period_end, age_min=age_min, age_max=age_max,
                            seed=invoice_rng.getrandbits(64), stable_ids=True, mode="training", fake=fake)
                        if errors := check_official_positions(invoice):
                            raise ValidationError(errors)
                        complex_count += 1
                    else:
                        scenario = scenarios[specialty]
                        if case_id:
                            scenario = replace(scenario, id=case_id, label=profile['label'])
                        if specialty in {v["specialty"] for v in indication_library().values()}:
                            indication=match(specialty,codes)
                            scenario=replace(scenario,id=case_id or indication["id"],label=indication["label"])
                        invoice = _compose(scenario, codes, consultation, period_start, period_end,
                                           invoice_rng, catalog, age_min, age_max, fake, profile.get('days'), profile.get('visits'),calendar,policy)
                    if policy:
                        invoice=policy.invoice_dates(invoice,invoice_rng)
                    if dynamic and plan.mode=="experimental":
                        invoice = invoice.model_copy(update={"notes":"EXPERIMENTELL: synthetischer Testbeleg. GOAE-Anwendbarkeit ungeprueft.",
                                                            "billing_rule":"Experimentelle GOAE-Testdaten (ungeprueft)"})
                    case_counts[invoice.scenario_id] += 1
                    visits = {}
                    for line in invoice.line_items:
                        visits.setdefault((line.service_date, line.encounter_id), []).append(line.code)
                    grouped_codes = tuple(tuple(items) for items in visits.values())
                    visit_count = len(visits)
                    consultation = any("1" in items for items in grouped_codes)
                    patient_number = f"P-{namespace}-{numbers[index]:04X}"
                    invoice = invoice.model_copy(update={
                        "invoice_number": f"RE-{namespace}-{numbers[index]:04X}",
                        "patient_number": patient_number,
                        "patient": invoice.patient.model_copy(update={"patient_number": patient_number}),
                    })
                    yield (index,invoice,layout,specialty,consultation,codes,indication,use_pathway,visits,grouped_codes,visit_count)
            prepared=perf_counter()
            planning=prepared-started
            jobs=render_ordered(documents(),1 if preview_limit else workers,cancel)
            for item,rendered,active_workers in jobs:
                index,invoice,layout,specialty,consultation,codes,indication,use_pathway,visits,grouped_codes,visit_count=item
                pdf_bytes,json_bytes,pdf_s,json_s=rendered
                timing["pdf_worker_s"]+=pdf_s
                timing["json_worker_s"]+=json_s
                writing=perf_counter()
                filenames = {kind: f"{invoice.invoice_number}.{kind}" for kind in ("pdf", "json")}
                (pairs/filenames["pdf"]).write_bytes(pdf_bytes)
                (pairs/filenames["json"]).write_bytes(json_bytes)
                if (not pdf_bytes.startswith(b"%PDF-") or not pdf_bytes.rstrip().endswith(b"%%EOF")
                        or Invoice.model_validate_json(json_bytes) != invoice):
                    raise ValueError(f"Training export failed verification for {invoice.invoice_number}.")
                variant=None
                if quality_mode!="Digital":
                    altered,variant=degrade(pdf_bytes,quality_mode,seed*10001+index)
                    variant["sha256"]=hashlib.sha256(altered).hexdigest()
                    (staged/"variants"/filenames["pdf"]).write_bytes(altered)
                if preview_limit:
                    printed = printed_lines(PdfReader(BytesIO(pdf_bytes)),layout)
                    if printed!=expected_lines(invoice,layout):
                        raise ValueError("Die Vorschau enthält unvollständige Positionen.")
                    samples.append((altered if variant else pdf_bytes,json.loads(json_bytes)))
                    if len(samples)==min(count,preview_limit):
                        return {"samples":samples}
                multipage += int(len(re.findall(rb"/Type /Page\b", pdf_bytes)) > 1)
                for kind, blob in (("pdf", pdf_bytes), ("json", json_bytes)):
                    info = ZipInfo(filenames[kind])
                    info.compress_type = ZIP_DEFLATED
                    archive.writestr(info, blob)
                record = {
                    "invoice_number": invoice.invoice_number, "specialty": specialty, "layout": layout,
                    "line_audit_version": 1, "age_range":[age_min,age_max],
                    "variant":variant,
                    "indication":indication["id"] if indication else None,"diagnosis":invoice.diagnosis,
                    "gross":str(invoice.totals.gross_eur),"materials":bool(invoice.materials),
                    "primary_codes_by_visit": None if use_pathway else list(codes), "consultation": consultation,
                    "service_codes_by_visit": list(visits.values()), "scenario": invoice.scenario_id,
                    "line_count": len(invoice.line_items), "files": filenames,
                    "sha256": {"pdf": hashlib.sha256(pdf_bytes).hexdigest(),
                               "json": hashlib.sha256(json_bytes).hexdigest()},
                }
                invoice_files.append(record)
                manifest.write(json.dumps(record, ensure_ascii=False) + "\n")
                layout_counts[layout] += 1
                visit_counts[visit_count] += 1
                line_counts[len(invoice.line_items)] += 1
                specialty_counts[specialty] += 1
                code_counts.update(line.code for line in invoice.line_items)
                structure_counts[specialty, grouped_codes] += 1
                composition_counts[specialty, tuple(sorted(line.code for line in invoice.line_items))] += 1
                table_counts[layout, visit_count, consultation] += 1
                timing["write_s"]+=perf_counter()-writing
                if progress and ((index + 1) % 25 == 0 or index + 1 == count):
                    progress(index + 1, count)
        missing = []
        for key in case_ids or []:
            profile = profiles[key]
            if profile.get("surgery"):
                continue  # Variable surgical combinations have no fixed target sequence.
            visits = tuple(tuple(sorted(("1",code))) if i == 0 and profile["consult"] else (code,)
                           for i,code in enumerate(profile["codes"]))
            if (profile["specialty"],visits) not in structure_counts:
                missing.append({"case": key, "visits": visits})
        coverage = {
            "cases": dict(case_counts),
            "missing_combinations": missing,
            "case_matrix": [{"specialty": p["specialty"], "case": k, "count": case_counts[k],
                             "selected": k in (case_ids or [])} for k,p in profiles.items()] +
                           [{"specialty": name, "case": s.id, "count": case_counts[s.id], "selected": True}
                            for name,s in scenarios.items() if case_counts[s.id]]+
                           [dict(specialty=s["specialty"],case=s["id"],count=case_counts[s["id"]],selected=False)
                            for s in indication_library().values() if case_counts[s["id"]]],
            "combinations": [{"specialty": spec, "visits": [list(v) for v in visits], "count": n}
                             for (spec,visits),n in structure_counts.most_common()],
            "unique_structures": len(structure_counts),
            "repeated_structures": count - len(structure_counts),
            "largest_structure_count": max(structure_counts.values()),
            "largest_structure_share": max(structure_counts.values()) / count,
            "unique_compositions_ignoring_visit_order": len(composition_counts),
            "largest_composition_share_ignoring_visit_order": max(composition_counts.values()) / count,
            "layouts": dict(layout_counts), "visits": dict(visit_counts), "lines": dict(line_counts),
            "specialties": dict(specialty_counts), "billed_codes": dict(code_counts),
            "layout_and_visit_count": [
                {"layout": layout, "visits": visits, "consultation": consultation, "count": n}
                for (layout, visits, consultation), n in sorted(table_counts.items())
            ],
        }
        report = {
            "created_at":datetime.now().astimezone().isoformat(timespec="seconds"),
            "purpose":purpose,"generator_version":"quality-v2","rule_version":"profiles-v2",
            "sampling":policy.model_dump(mode="json") if policy else "legacy",
            "requirements":requirements,"eligible":choices,
            "dataset_version": PLAN_VERSION, "count": count, "seed": seed,
            "balance_specialties": balance_specialties, "max_visits": max_visits,
            "requested_cases": case_ids, "planned_cases": plan.case_ids if isinstance(plan, CaseSelection) else None,
            "selected_layouts": list(document_layouts) if document_layouts is not None else list(TRAINING_LAYOUTS),
            "complex_pathway_invoices": complex_count,
            "source": source, "model": model_name if attempts else None, "planning_calls": attempts,
            "catalog_version": library.catalog_version,
            "official_snapshot": official_schedule()["source"],
            "period_start": period_start.isoformat(), "period_end": period_end.isoformat(),
            "age_min": age_min, "age_max": age_max, "coverage": coverage,
            "composition_scope": "Configured diagnostic visits and, when selected, configured ophthalmic pathways.",
            "structure_definition": "Specialty and ordered visits, each with its billed service codes.",
            "invoices": invoice_files,
        }
        (staged / "plan.json").write_text(plan.model_dump_json(indent=2), encoding="utf-8")
        if dynamic:
            report.update(request_mode=plan.mode, delivery=plan.delivery, source="materialized", model=plan.model, provider=plan.provider,
                          model_revision=plan.model_revision, planning_history_calls=sum("attempt" in e for e in plan.history),
                          plan_sha256=hashlib.sha256((staged/"plan.json").read_bytes()).hexdigest(), allocation=plan.brief.model_dump(), rules=plan.rules)
        if dynamic and plan.delivery != "both":
            name = f"{plan.delivery}-only.zip"
            with ZipFile(staged/name,"w",ZIP_DEFLATED) as subset, ZipFile(staged/"invoices.zip") as original:
                for record in invoice_files:
                    filename = record["files"][plan.delivery]
                    subset.writestr(original.getinfo(filename),original.read(filename))
            report["delivery_archive"] = name
        if quotas and dict(specialty_counts)!=quotas:
            raise ValueError("Die erzeugten Fachrichtungen weichen vom Plan ab.")
        if quality_mode!="Digital":
            with ZipFile(staged/"variants.zip","w",ZIP_DEFLATED) as scans:
                for r in invoice_files:
                    for kind,name in r["files"].items():
                        path=staged/("variants" if kind=="pdf" else "pairs")/name
                        scans.write(path,name)
                scans.write(staged/"manifest.jsonl","manifest.jsonl")
        report.update(quality_mode=quality_mode,multipage=multipage, quotas=quotas, planning=planning_stats)
        if planning_stats and planning_stats.get("model"):
            report.update(model=planning_stats["model"],provider=planning_stats["provider"],
                          planning_calls=planning_stats["calls"],source="ai")
        if quotas or dynamic:
            report["studio_settings"] = dict(quality_mode=quality_mode,sampling=report["sampling"],requirements=requirements,quotas=quotas,layouts=document_layouts,ages=[age_min,age_max],
                                            start=period_start.isoformat(),end=period_end.isoformat(),seed=seed,
                                            max_visits=max_visits)
        verifying=perf_counter()
        quality = audit_batch(staged, report, catalog,cancel=cancel,on_check=on_check)
        timing.update(dict(workers=active_workers,prepare_s=planning,validation_s=perf_counter()-verifying,
                           generation_s=verifying-prepared-timing["write_s"],archive_bytes=(staged/"invoices.zip").stat().st_size))
        report["timing"]=dict(timing)
        if quality["errors"]:
            raise ValueError(str(quality["errors"][:3]))
        report["quality"] = quality
        report["generation_seconds"] = round(perf_counter()-started,3)
        (staged / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        if cancel and cancel():
            raise ValueError("Erstellung abgebrochen.")
        # Antivirus and file indexers can briefly hold a new archive on Windows.
        from time import sleep
        for attempt in range(6):
            try:
                staged.rename(run_dir)
                break
            except PermissionError:
                if attempt==5 or run_dir.exists():
                    raise
                sleep(.08*2**attempt)
    return {**report, "run_dir": str(run_dir)}
