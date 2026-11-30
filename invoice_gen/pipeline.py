"""Run one demo batch into its own folder. Previous runs are left in place."""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from collections import Counter
from dataclasses import replace
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from random import Random
from secrets import randbits

from invoice_gen.assemble import assemble_invoice
from invoice_gen.catalog import ServiceCatalog
from invoice_gen.cohorts import Cohort, load_outpatient_modules
from invoice_gen.export_json import write_invoice_json
from invoice_gen.export_pdf import write_invoice_pdf
from invoice_gen.llm_client import LLMClient, LLMGenerationError, plan_profiles, request_case_plan
from invoice_gen.models import Invoice
from invoice_gen.official_schedule import check_official_positions, official_schedule
from invoice_gen.plans import PlanRejected, unsupported_request
from invoice_gen.rule_based import rule_based_plan
from invoice_gen.scenarios import ScenarioLibrary
from invoice_gen.timelines import PatientTimeline
from invoice_gen.validators import ValidationError, diagnostic_rules, ent_rules


class UnsupportedScenarioRequest(Exception):
    pass


def diagnostic_profiles_by_code(library: ScenarioLibrary) -> dict[str, str]:
    profiles = {}
    for scenario in library.scenarios:
        if scenario.diagnostic:
            for code in scenario.one_of_codes:
                if code in profiles:
                    raise ValueError(f"Diagnostic code {code} has multiple target profiles")
                profiles[code] = scenario.id
    return profiles


def _assign_scenarios(chosen: list[str], count: int) -> list[str]:
    if count >= len(chosen):
        return [chosen[index % len(chosen)] for index in range(count)]
    return chosen[:count]


def _random_assignment(candidates: list[str], count: int, seed: int) -> list[str]:
    rng = Random(f"scenario-selection:{seed}")
    assignment = []
    while len(assignment) < count:
        assignment.extend(rng.sample(candidates, len(candidates)))
    return assignment[:count]


def _quality(assignment: list[str], cases: list[dict], *, exported: bool) -> dict:
    by_scenario = {
        scenario_id: {"requested": 0, "passed": 0, "failed": 0, "not_processed": 0, "pass_rate": None}
        for scenario_id in assignment
    }
    for scenario_id in assignment:
        by_scenario[scenario_id]["requested"] += 1
    check_summary: dict[str, Counter] = {}
    for case in cases:
        by_scenario[case["scenario_id"]][case["status"]] += 1
        for name, result in case["checks"].items():
            counts = check_summary.setdefault(name, Counter())
            counts["checked"] += 1
            counts[result] += 1
    for row in by_scenario.values():
        processed = row["passed"] + row["failed"]
        row["not_processed"] = row["requested"] - processed
        if processed:
            row["pass_rate"] = row["passed"] / processed
    return {
        "by_scenario": by_scenario,
        "rejected_cases": sum(row["failed"] for row in by_scenario.values()),
        "issues_by_stage": dict(Counter(issue["stage"] for case in cases for issue in case["issues"])),
        "cases": cases,
        "validation_checks": {
            name: {key: counts[key] for key in ("checked", "passed", "failed")}
            for name, counts in check_summary.items()
        },
        "invoices_exported": len(cases) if exported else 0,
        "note": "Pass rate measures implemented scenario and invoice checks among processed cases. Clinical accuracy, completeness of GOÄ coverage and real-world distributions require independent reference data.",
    }


def run_batch(
    *,
    mode: str,
    scenario_id: str,
    user_request: str,
    count: int,
    period_start: date,
    period_end: date,
    age_min: int,
    age_max: int,
    seed: int | None,
    catalog: ServiceCatalog,
    library: ScenarioLibrary,
    output_root: Path,
    client: LLMClient | None = None,
    model_name: str | None = None,
    scenario_ids: list[str] | None = None,
    export_formats: tuple[str, ...] = ("json", "pdf"),
    cohort: Cohort | None = None,
    random_scenarios: bool = False,
    diagnostic_consultation: str = "vary",
    service_targets: dict[str, int] | None = None,
    timeline: PatientTimeline | None = None,
) -> dict:
    if mode not in {"llm", "rule-based"}:
        raise ValueError("mode must be 'llm' or 'rule-based'")
    limit = (50 if cohort else 100) if mode == "rule-based" else 10
    if not 1 <= count <= limit:
        raise ValueError(f"Select 1 to {limit} cases for this mode")
    if period_end < period_start or not 0 <= age_min <= age_max <= 120:
        raise ValueError("Check the service period and patient age range")
    if diagnostic_consultation not in {"vary", "with", "without"} or (mode == "llm" and diagnostic_consultation != "vary"):
        raise ValueError("Select a supported diagnostic consultation setting")
    formats = tuple(dict.fromkeys(export_formats))
    if not formats or set(formats) - {"json", "pdf"}:
        raise ValueError("select PDF, JSON, or both for export")
    reproducible = mode == "rule-based"
    if seed is None and (reproducible or random_scenarios):
        seed = randbits(63)

    all_profile_codes = set().union(*(scenario.allowed_codes() for scenario in library.scenarios))
    profile_selector = mode == "llm" and hasattr(client, "select_profiles") and cohort is None
    offerings = catalog.by_code()

    def select_cases(ids, extra=None):
        candidates = {s.id: {"case": s.label, "services": [offerings[c].description for c in sorted(s.allowed_codes())]}
                      for s in library.scenarios if s.id in ids and s.min_period_days <= (period_end - period_start).days
                      and (not s.diagnostic or age_min >= 18)}
        candidates.update(extra or {})
        return plan_profiles(client, user_request, count, candidates)

    targeted_codes = []
    visit_dates = []
    if timeline is not None:
        if (mode != "rule-based" or cohort or random_scenarios or scenario_ids is not None
                or service_targets is not None or diagnostic_consultation != "without"):
            raise ValueError("Patient timelines require independent diagnostic procedures without consultation")
        if age_min < 18 or count != timeline.patients * len(timeline.steps):
            raise ValueError("Select adult patients and one invoice for each scheduled visit")
        profiles = diagnostic_profiles_by_code(library)
        if any(step.code not in profiles for step in timeline.steps):
            raise ValueError("Select a supported primary diagnostic procedure for every visit")
        visit_dates = timeline.schedule(period_start, period_end, seed)
        targeted_codes = [step.code for step in timeline.steps] * timeline.patients
        assignment = [profiles[code] for code in targeted_codes]
        chosen = list(dict.fromkeys(assignment))
    elif service_targets is not None:
        if mode != "rule-based" or cohort is not None or random_scenarios or scenario_ids is not None:
            raise ValueError("Exact service counts require a separate rule-based batch")
        if age_min < 18:
            raise ValueError("Diagnostic profiles are configured for adults")
        profiles = diagnostic_profiles_by_code(library)
        for code, amount in sorted(service_targets.items()):
            if code not in profiles or type(amount) is not int or not 1 <= amount <= count:
                raise ValueError(f"Invalid diagnostic code or target count: {code} = {amount}")
            targeted_codes.extend([code] * amount)
        if len(targeted_codes) != count:
            raise ValueError("The sum of service targets must equal the invoice count")
        Random(f"diagnostic-targets:{seed}").shuffle(targeted_codes)
        assignment = [profiles[code] for code in targeted_codes]
        chosen = list(dict.fromkeys(assignment))
    elif random_scenarios:
        if cohort is not None or scenario_ids is not None:
            raise ValueError("Random scenarios cannot be combined with a fixed selection")
        config = load_outpatient_modules()
        groups = config["groups"]
        days = (period_end - period_start).days
        if days < 0:
            raise ValueError("The service period ends before it starts")
        eligible = [scenario.id for scenario in library.scenarios if days >= scenario.min_period_days and (not scenario.diagnostic or age_min >= 18)]
        if set(library.ids()) & groups.keys():
            raise ValueError("Duplicate ID across scenario and outpatient catalogs")
        if not eligible and not groups:
            raise ValueError("No configured cases fit the service period")
        if profile_selector:
            assignment = select_cases(eligible, {key: info["label"] for key, info in groups.items()})
        else:
            assignment = _random_assignment([*eligible, *groups], count, seed)
        chosen = list(dict.fromkeys(assignment))
        selected_counts = Counter(group for group in assignment if group in groups)
        if selected_counts:
            cohort = Cohort(config, dict(selected_counts), config["template"]["default_follow_up_days"])
            cohort_library = cohort.invoice_library(library)
            library = replace(
                library,
                scenarios=(*library.scenarios, *cohort_library.scenarios),
                sources=tuple(dict.fromkeys((*library.sources, *cohort_library.sources))),
            )
    elif cohort:
        assignment = cohort.assignment
        if count != len(assignment):
            raise ValueError("Patient counts do not match the requested batch size")
        chosen = list(dict.fromkeys(assignment))
        library = cohort.invoice_library(library)
    else:
        chosen = list(dict.fromkeys(scenario_ids or [scenario_id]))
        for item in chosen:
            if library.by_id(item).diagnostic and age_min < 18:
                raise ValueError("Diagnostic profiles are configured only for adult patients (18 or older)")
        assignment = _assign_scenarios(chosen, count)
        refusal = unsupported_request(
            user_request,
            library.by_id(assignment[0]),
            selected_ids=set(chosen),
            scenarios=library.scenarios,
            unsupported_terms=library.unsupported_request_terms,
        )
        if refusal:
            raise UnsupportedScenarioRequest(refusal)
        if profile_selector:
            assignment = select_cases(chosen)
            chosen = list(dict.fromkeys(assignment))
    if mode == "llm" and client is None:
        raise ValueError("LLM mode needs a client. Rule-based demo is a separate explicit mode.")

    started = time.perf_counter()
    cohort_groups = set(cohort.counts) if cohort else set()
    rng = Random(seed)
    # Seed each invoice by the batch and its position, including the scenario settings.
    parameters = {
        "scenario_ids": chosen,
        "count": count,
        "period_start": period_start.isoformat(),
        "period_end": period_end.isoformat(),
        "age_min": age_min,
        "age_max": age_max,
    }
    if random_scenarios:
        parameters["scenario_selection"] = "random"
    if service_targets is not None:
        parameters["scenario_selection"] = "exact_service_counts"
        parameters["service_targets"] = dict(sorted(service_targets.items()))
    if timeline:
        parameters["scenario_selection"] = "patient_timelines"
        parameters["timeline"] = timeline.model_dump(mode="json")
    if diagnostic_consultation != "vary":
        parameters["diagnostic_consultation"] = diagnostic_consultation
    if profile_selector:
        parameters["scenario_selection"] = "validated_llm_profile_list"
        parameters["approved_profiles"] = assignment
    if cohort:
        parameters["cohort"] = {
            "module_version": cohort.configuration["version"],
            "groups": dict(Counter(cohort.assignment)),
            "follow_up_days": cohort.follow_up_days,
        }
    invoice_rng = Random(json.dumps([seed, parameters], sort_keys=True))
    built: list[tuple] = []
    totals = {
        "schema_attempts": 0,
        "schema_passes": 0,
        "retries": 0,
        "rejected": 0,
        "passed_on_first_attempt": 0,
        "corrected_after_retry": 0,
    }
    request_ids: list[str] = []
    prior_code_sets: list[list[str]] = []
    case_checks: list[dict] = []

    seen_invoices = set()
    seen_patients = set()
    profile_counts = Counter()
    observed_targets = Counter()
    first_patient = None
    for index, assigned_id in enumerate(assignment):
        scenario = library.by_id(assigned_id)
        case_check = {
            "case_number": index + 1,
            "scenario_id": assigned_id,
            "specialty": scenario.specialty or catalog.specialty,
            "status": "failed",
            "checks": {},
            "issues": [],
        }
        case_checks.append(case_check)
        if mode == "llm":
            try:
                plan, stats = request_case_plan(
                    client,
                    user_request=user_request,
                    scenario=scenario,
                    catalog=catalog,
                    library=library,
                    period_start=period_start,
                    period_end=period_end,
                    age_min=age_min,
                    age_max=age_max,
                    invoice_index=index + 1,
                    invoice_count=count,
                    prior_code_sets=prior_code_sets,
                )
            except LLMGenerationError as exc:
                for key in totals:
                    totals[key] += exc.stats.get(key, 0)
                case_check["issues"] = exc.stats["issues"]
                exc.stats = {**exc.stats, **totals, "request_ids": request_ids + exc.stats["request_ids"]}
                exc.quality = _quality(assignment, case_checks, exported=False)
                raise
            case_check["issues"] = stats["issues"]
            for key in totals:
                totals[key] += stats.get(key, 0)
            request_ids.extend(str(item) for item in stats.get("request_ids") or [])
        else:
            variation = (seed or 0) + profile_counts[assigned_id]
            if targeted_codes:
                code = targeted_codes[index]
                alternative = scenario.one_of_codes.index(code)
                include = diagnostic_consultation == "with" or (
                    diagnostic_consultation == "vary" and (seed + observed_targets[code]) % 2 == 0
                )
                variation = alternative if include else alternative + len(scenario.one_of_codes)
            elif scenario.diagnostic and diagnostic_consultation != "vary":
                size = len(scenario.one_of_codes)
                variation = variation % size + (size if diagnostic_consultation == "without" else 0)
            plan = rule_based_plan(scenario, rng, variation=variation)
            profile_counts[assigned_id] += 1
        if assigned_id in cohort_groups:
            # Output labels and codes come from the documented modules.
            plan = plan.model_copy(update={"case_summary": f"Synthetic outpatient consultation. {scenario.label}."})
        invoice_seed = None if seed is None else seed + index
        if reproducible:
            invoice_seed = invoice_rng.getrandbits(128)
        case_start = period_start
        returning_patient = None
        if timeline:
            visit_index = index % len(timeline.steps)
            case_start = visit_dates[index]
            if visit_index:
                returning_patient = first_patient
            encounter = f"visit-{visit_index + 1}"
            plan = plan.model_copy(update={"events": [
                event.model_copy(update={"encounter_id": encounter}) for event in plan.events
            ]})
        elif scenario.diagnostic:
            case_start += timedelta(days=rng.randrange((period_end - period_start).days + 1))
        check_results: dict[str, list[str]] = {}
        try:
            invoice = assemble_invoice(
                plan,
                scenario,
                catalog,
                period_start=case_start,
                period_end=case_start if timeline else period_end,
                returning_patient=returning_patient.model_copy(deep=True) if returning_patient else None,
                age_min=age_min,
                age_max=age_max,
                seed=invoice_seed,
                mode="LLM" if mode == "llm" else "Rule-based demo",
                stable_ids=reproducible,
                check_results=check_results,
            )
            check_results["official_source"] = check_official_positions(invoice)
            if check_results["official_source"]:
                raise ValidationError(check_results["official_source"])
            if targeted_codes:
                primary = [row.code for row in invoice.line_items if row.code != "1"]
                target = targeted_codes[index]
                errors = [] if primary == [target] else [f"Expected diagnostic service {target}, found {primary}"]
                check_results["service_target"] = errors
                if errors:
                    raise ValidationError(errors)
                observed_targets[primary[0]] += 1
            expected_events = Counter(
                (case_start + timedelta(days=e.day_offset), e.encounter_id, e.code) for e in plan.events
            )
            billed_events = Counter((i.service_date, i.encounter_id, i.code) for i in invoice.line_items)
            link_errors = []
            if billed_events != expected_events:
                link_errors.append("Invoice services, visit identifiers or dates differ from the validated case plan")
            if invoice.scenario_id != assigned_id or invoice.diagnosis != scenario.label:
                link_errors.append("Invoice case description or scenario reference differs from its profile")
            if invoice.invoice_number in seen_invoices:
                link_errors.append("Duplicate invoice number in batch")
            if timeline:
                timeline_errors = []
                if returning_patient is not None and invoice.patient != returning_patient:
                    timeline_errors.append("Returning patient identity differs from the first visit")
                if invoice.service_period_start != visit_dates[index] or invoice.issue_date != visit_dates[index]:
                    timeline_errors.append("Visit or invoice date differs from the scheduled date")
                check_results["timeline_links"] = timeline_errors
                if timeline_errors:
                    raise ValidationError(timeline_errors)
            if returning_patient is None and invoice.patient_number in seen_patients:
                link_errors.append("Duplicate patient number in independent synthetic cases")
            if invoice.patient_number != invoice.patient.patient_number:
                link_errors.append("Patient reference differs from the invoice patient")
            check_results["batch_links"] = link_errors
            if link_errors:
                raise ValidationError(link_errors)
            if timeline and returning_patient is None:
                first_patient = invoice.patient.model_copy(deep=True)
            seen_invoices.add(invoice.invoice_number)
            seen_patients.add(invoice.patient_number)
        except (PlanRejected, ValidationError) as exc:
            if isinstance(exc, PlanRejected):
                stage = exc.stage
            elif check_results.get("timeline_links"):
                stage = "timeline_links"
            elif check_results.get("service_target"):
                stage = "service_target"
            elif check_results.get("batch_links"):
                stage = "batch_links"
            else:
                stage = "official_source" if check_results.get("official_source") else "invoice_rules"
            case_check["checks"] = {name: "failed" if errors else "passed" for name, errors in check_results.items()}
            case_check["issues"].append({"stage": stage, "errors": exc.errors})
            exc.quality = _quality(assignment, case_checks, exported=False)
            raise
        case_check["checks"] = dict.fromkeys(check_results, "passed")
        case_check["status"] = "passed"
        prior_code_sets.append([item.code for item in invoice.line_items])
        built.append((invoice, plan, assigned_id))

    invoices = []
    code_sets: list[tuple[str, ...]] = []
    ids: list[str] = []
    used_scenarios: list[str] = []
    gross_values: list[str] = []
    for invoice, plan, assigned_id in built:
        stem = f"{invoice.invoice_number}-{invoice.patient_number}"
        ids.append(invoice.invoice_number)
        code_sets.append(tuple(item.code for item in invoice.line_items))
        used_scenarios.append(assigned_id)
        gross_values.append(str(invoice.totals.gross_eur))
        visits = {}
        for row in invoice.line_items:
            visit = visits.setdefault(row.encounter_id, {
                "id": f"{invoice.patient_number}/{row.encounter_id}", "patient_id": invoice.patient_number,
                "invoice_id": invoice.invoice_number, "date": row.service_date.isoformat(), "services": [],
            })
            visit["services"].append({"code": row.code, "description": row.description})
        invoices.append(
            {
                "invoice_number": invoice.invoice_number,
                "scenario_id": assigned_id,
                "diagnosis": invoice.diagnosis,
                "patient_id": invoice.patient_number, "birth_date": invoice.patient.birth_date.isoformat(),
                "specialty": invoice.provider.specialty, "visits": list(visits.values()),
                "gross_eur": str(invoice.totals.gross_eur),
                "codes": [item.code for item in invoice.line_items],
                "files": {kind: f"{stem}.{kind}" for kind in formats},
                "case_summary": plan.case_summary,
            }
        )

    schema_rate = None
    if mode == "llm" and totals["schema_attempts"]:
        schema_rate = round(totals["schema_passes"] / totals["schema_attempts"], 4)
    selected_codes = sorted(set().union(*(library.by_id(key).allowed_codes() for key in chosen)))
    used_codes = sorted({code for codes in code_sets for code in codes})
    set_counts = Counter(tuple(sorted(set(codes))) for codes in code_sets)
    schedule = official_schedule()
    amounts = [Decimal(value) for value in gross_values]
    report = {
        "coverage": {
            "all_profile_codes": sorted(all_profile_codes),
            "scope": "Configured codes of profiles drawn or selected in this run",
            "configured_codes": selected_codes, "used_codes": used_codes,
            "unused_codes": sorted(set(selected_codes) - set(used_codes)),
            "service_sets": [{"codes": list(codes), "invoices": n} for codes, n in set_counts.most_common()],
        },
        "official_schedule": {
            **schedule["source"],
            "positions": len(schedule["services"]),
            "sections_with_positions": len({entry["section"] for entry in schedule["services"]}),
        },
        "mode": "LLM" if mode == "llm" else "Rule-based demo",
        "api_response_used": mode == "llm",
        "model": model_name if mode == "llm" else None,
        "request_ids": request_ids,
        "prompt_version": library.prompt_version,
        "catalog_version": library.catalog_version,
        "generation_version": library.generation_version,
        "rule_provenance": library.rule_provenance,
        "scenario_id": assignment[0],
        "scenario_ids": used_scenarios,
        "seed_note": (
            "Use the same seed, settings, catalog and software versions to reproduce the invoice files."
            if reproducible else "The LLM can return different case plans across runs."
        ),
        "seed": seed,
        "parameters": parameters,
        "export_formats": list(formats),
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "disclaimer": library.disclaimer,
        "sources": list(library.sources),
        "checks": {
            "llm_schema_pass_rate": schema_rate,
            "passed_on_first_attempt": totals["passed_on_first_attempt"],
            "corrected_after_retry": totals["corrected_after_retry"],
            "invoices_passing_implemented_rules": len(invoices),
            "invoices_requested": count,
            "rejected_results": totals["rejected"],
            "correction_attempts": totals["retries"],
            "invoice_ids_unique": len(ids) == len(set(ids)),
            "distinct_scenarios": len(set(used_scenarios)),
            "distinct_service_sets": len({frozenset(codes) for codes in code_sets}),
            "line_counts_by_code": dict(sorted(Counter(code for codes in code_sets for code in codes).items())),
            "invoice_counts_by_specialty": dict(Counter(case["specialty"] for case in case_checks)),
            "gross_eur_values": gross_values,
            "gross_eur_summary": {"min": str(min(amounts)), "max": str(max(amounts)),
                                  "sum": str(sum(amounts))},
            "service_lines_checked": sum(len(codes) for codes in code_sets),
            "distinct_goae_codes": len({code for codes in code_sets for code in codes}),
            "distinct_synthetic_patients": len({invoice.patient_number for invoice, _, _ in built}),
            "note": "These counts are checks implemented in this demo. They are not a medical-accuracy score and not evidence of similarity to real invoices.",
        },
        "invoices": invoices,
    }
    if timeline:
        grouped = {}
        for item in invoices:
            patient = grouped.setdefault(item["patient_id"], {"patient_id": item["patient_id"],
                                         "birth_date": item["birth_date"], "visits": []})
            patient["visits"].append({**item["visits"][0], "specialty": item["specialty"],
                                      "case": item["diagnosis"], "gross_eur": item["gross_eur"]})
        for patient in grouped.values():
            patient["total_eur"] = str(sum(Decimal(v["gross_eur"]) for v in patient["visits"]))
        report["patient_timelines"] = list(grouped.values())
    if service_targets is not None:
        report["recipe"] = {
            "schema_version": "diagnostic-batch-v1", "catalog_version": library.catalog_version,
            "generation_version": library.generation_version, "tariff_sha256": schedule["source"]["sha256"],
            "service_targets": dict(sorted(service_targets.items())), "seed": seed,
            "period_start": period_start.isoformat(), "period_end": period_end.isoformat(),
            "age_min": age_min, "age_max": age_max, "export_formats": list(formats),
            "diagnostic_consultation": diagnostic_consultation,
        }
        report["service_targets"] = [
            {"code": code, "requested": n, "observed": observed_targets[code]}
            for code, n in sorted(service_targets.items())
        ]
    offerings = catalog.by_code()
    reviewed = ent_rules()
    report["coverage"]["services"] = [
        {
            "code": code, "name": offerings[code].description,
            "official_points": schedule["by_code"][code]["points"],
            "base_eur": str(offerings[code].einfachsatz_eur),
            "tariff_build": schedule["source"]["xml_build"], "tariff_source": schedule["source"]["url"],
            "profile_factor_bounds": {
                key: [str(value) for value in library.by_id(key).factor_bounds(code)]
                for key in chosen if code in library.by_id(key).allowed_codes()
            },
            "combination_review": reviewed["version"] if code in reviewed["services"] else (
                "One diagnostic procedure, optionally one separate consultation; simple rate"
                if any(library.by_id(key).diagnostic and code in library.by_id(key).one_of_codes for key in chosen)
                else "partial project checks"
            ),
            "source_conditions": schedule["by_code"][code]["description"],
            "reviewed_encounter_exclusions": sorted({
                other for left, right in diagnostic_rules()["encounter_exclusions"] + reviewed["encounter_exclusions"]
                for group, opposite in ((left, right), (right, left)) if code in group for other in opposite
            }),
            "effective_from": None, "effective_until": None,
        }
        for code in selected_codes if code in offerings and code in schedule["by_code"]
    ]
    if any(library.by_id(key).diagnostic for key in chosen):
        report["diagnostic_rules"] = {k: v for k, v in diagnostic_rules().items() if k != "groups"}
    if set(used_codes).intersection(ent_rules()["services"]):
        report["audiometry_rules"] = ent_rules()
    if cohort:
        dataset, report["cohort"] = cohort.build_dataset([
            invoice for invoice, _, group in built if group in cohort_groups
        ])
        for case in case_checks:
            if case["scenario_id"] in cohort_groups:
                case["checks"]["cohort_links"] = "passed"

    output_root.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%dT%H%M%S")
    run_dir = output_root / f"run-{stamp}-{uuid.uuid4().hex[:8]}"
    with TemporaryDirectory(dir=output_root, prefix=".staging-") as temp:
        staged = Path(temp) / "run"
        staged.mkdir()
        for (invoice, _, _), item, case in zip(built, invoices, case_checks, strict=True):
            for kind, filename in item["files"].items():
                path = staged / filename
                if path.exists():
                    raise RuntimeError(f"duplicate invoice filename: {filename}")
                if kind == "json":
                    write_invoice_json(invoice, path)
                    if Invoice.model_validate_json(path.read_bytes()) != invoice:
                        raise RuntimeError(f"JSON export differs from the validated invoice {invoice.invoice_number}")
                else:
                    write_invoice_pdf(invoice, path, reproducible=reproducible)
                    data = path.read_bytes()
                    if not data.startswith(b"%PDF-") or not data.rstrip().endswith(b"%%EOF"):
                        raise RuntimeError(f"Incomplete PDF export for invoice {invoice.invoice_number}")
                item.setdefault("sha256", {})[kind] = hashlib.sha256(path.read_bytes()).hexdigest()
                case["checks"][f"{kind}_export"] = "passed"
                item[kind] = str(run_dir / filename)
        if cohort:
            (staged / report["cohort"]["file"]).write_text(
                json.dumps(dataset, ensure_ascii=False, indent=2), encoding="utf-8",
            )
        report["quality"] = _quality(assignment, case_checks, exported=True)
        report["elapsed_seconds"] = round(time.perf_counter() - started, 3)
        (staged / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        staged.rename(run_dir)
    report["run_dir"] = str(run_dir)
    return report
