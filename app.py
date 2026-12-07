"""Small demo UI. LLM mode is offered only when the API settings are present."""

from __future__ import annotations

import json
import os
import zipfile
from datetime import date, timedelta
from pathlib import Path

import streamlit as st

from invoice_gen.catalog import ServiceCatalog, load_catalog
from invoice_gen.cohorts import Cohort, load_outpatient_modules
from invoice_gen.llm_client import LLMGenerationError, LLMUnavailable, client_from_env
from invoice_gen.pipeline import UnsupportedScenarioRequest, diagnostic_profiles_by_code, run_batch
from invoice_gen.official_schedule import official_schedule
from invoice_gen.plans import PlanRejected
from invoice_gen.recipes import DiagnosticRecipe
from invoice_gen.timelines import PatientTimeline, VisitStep
from invoice_gen.integrity import verify_invoice_zip
from invoice_gen.scenarios import ScenarioLibrary, load_scenarios
from invoice_gen.export_pdf import TRAINING_LAYOUTS
from invoice_gen.batch_review import audit_batch, score_summary_path, write_json
from invoice_gen.case_profiles import case_profiles, read_plan
from invoice_gen.training import run_training_dataset, training_offerings
from invoice_gen.training_plan import MAX_TRAINING_INVOICES, TrainingPlan, training_planner_from_env, gemini_training_planner
from invoice_gen.validators import ValidationError, ent_rules

ROOT = Path(__file__).resolve().parent


def _load_env() -> None:
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv(ROOT / ".env")


def _zip_run(run_dir: Path) -> bytes:
    import io

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(run_dir.iterdir()):
            if path.is_file() and path.name not in {"report.json", "cohort.json"}:
                archive.write(path, arcname=path.name)
    return buffer.getvalue()


def _show_quality(quality: dict) -> None:
    st.subheader("Validation by scenario")
    rows = []
    for scenario_id, row in quality["by_scenario"].items():
        rate = row["pass_rate"]
        rows.append({
            "Scenario": scenario_id,
            "Requested": row["requested"],
            "Passed": row["passed"],
            "Failed": row["failed"],
            "Not processed": row["not_processed"],
            "Pass rate": f"{rate:.1%}" if rate is not None else "—",
        })
    st.dataframe(rows, hide_index=True)
    st.caption(f"Invoices exported: {quality['invoices_exported']}. {quality['note']}")
    st.caption(f"Rejected cases: {quality['rejected_cases']}. Issues include rejected planning attempts.")
    if quality["issues_by_stage"]:
        st.table([{"Stage": stage, "Issues": n} for stage, n in quality["issues_by_stage"].items()])
    check_labels = {
        "timeline_links": "Patient identity and scheduled visit dates",
        "service_target": "Requested diagnostic service",
        "batch_links": "Unique invoice numbers and consistent patient references",
        "scenario_rules": "Scenario constraints",
        "required_fields": "Required fields",
        "chronology": "Dates and chronology",
        "invoice_amounts": "Line amounts and totals",
        "goae_catalog_and_rules": "Implemented GOÄ billing checks",
        "official_source": "Base amounts vs official Anlage points",
        "json_export": "JSON round trip",
        "pdf_export": "PDF file structure",
        "cohort_links": "Unique patient IDs and linked encounters",
    }
    if quality.get("validation_checks"):
        st.table([
            {"Check": check_labels[key], **result}
            for key, result in quality["validation_checks"].items()
        ])
    stage_labels = {
        "llm_schema": "LLM response format",
        "timeline_links": "Patient identity and scheduled visit dates",
        "service_target": "Requested diagnostic service",
        "batch_links": "Batch identifiers and references",
        "scenario_rules": "Scenario rules",
        "catalog": "Service catalog",
        "invoice_rules": "Invoice validation",
        "official_source": "Official GOÄ points",
    }
    if any(case["issues"] for case in quality["cases"]):
        with st.expander("Validation issues and retries"):
            for case in quality["cases"]:
                for issue in case["issues"]:
                    stage = stage_labels[issue["stage"]]
                    attempt = f" · Attempt {issue['attempt']}" if "attempt" in issue else ""
                    st.write(f"Case {case['case_number']} · {case['scenario_id']} · {stage}{attempt}")
                    for error in issue["errors"]:
                        st.text(error)


def _show_coverage(report):
    coverage = report["coverage"]
    st.subheader("Coverage of selected profiles")
    st.write(f"{len(coverage['used_codes'])} of {len(coverage['configured_codes'])} configured GOÄ codes occurred in this batch.")
    st.table([{"Service set": ", ".join(row["codes"]), "Invoices": row["invoices"]}
              for row in coverage["service_sets"]])
    if coverage["unused_codes"]:
        st.caption("Configured codes absent from this batch: " + ", ".join(coverage["unused_codes"]))
    with st.expander("Rules and gaps for these services"):
        for entry in coverage["services"]:
            st.write(f"GOÄ {entry['code']} · {entry['name']} · {entry['official_points']} points · €{entry['base_eur']} base")
            st.caption(f"Combination checks: {entry['combination_review']}. Source build: {entry['tariff_build']}.")
        st.caption("Individual rule validity periods are unverified. The profiles cover selected billing combinations.")
    st.caption("There is no verified reference distribution for clinical realism.")


def _show_catalog(library) -> None:
    schedule = official_schedule()
    supported_codes = set().union(*(scenario.allowed_codes() for scenario in library.scenarios))
    with st.expander("Official GOÄ catalogue"):
        st.caption(
            f"{len(schedule['services']):,} positions in the imported Anlage. "
            f"Current scenarios use {len(supported_codes)} configured codes across "
            f"{len(library.scenarios)} scenarios. XML build {schedule['source']['xml_build']}."
        )
        section = st.selectbox(
            "GOÄ section",
            [None, *schedule["sections"]],
            format_func=lambda key: f"{key} · {schedule['sections'][key]}" if key else "All sections",
        )
        query = st.text_input("Find a GOÄ code or description").strip().casefold()
        results = [
            {"Code": entry["code"], "Section": entry["section"], "Description": entry["description"],
             "Points": entry["points"], "Used by a scenario": entry["code"] in supported_codes}
            for entry in schedule["services"]
            if (section is None or section == entry["section"])
            and (query in entry["code"].casefold() or query in entry["description"].casefold())
        ]
        if results:
            st.caption(f"Showing {min(len(results), 100)} of {len(results)} results.")
            st.dataframe(results[:100], hide_index=True)
        else:
            st.info("No fee positions match. Section A lists special rules for codes in other sections.")
        st.caption("Blank points in the source can indicate a context-dependent value. The catalogue is a reference for expanding scenarios.")


def _show_cohort(
    catalog: ServiceCatalog, library: ScenarioLibrary, *,
    llm_ready: bool, specialty: str, group_ids: tuple[str, ...],
) -> None:
    config = load_outpatient_modules()
    groups = {key: config["groups"][key] for key in group_ids}
    state_key = f"cohort_report_{specialty}"
    st.subheader(specialty)
    st.caption("Generate linked synthetic patients, documented conditions, visits, and GOÄ invoices.")
    mode = "rule-based"
    if llm_ready:
        mode = st.radio("Cohort planning mode", ["rule-based", "llm"], horizontal=True)
    columns = st.columns(len(groups))
    counts = {
        group: column.number_input(
            info["label"], min_value=0, max_value=50, value=2 if len(info["modules"]) == 1 else 1,
        )
        for (group, info), column in zip(groups.items(), columns, strict=True)
    }
    st.caption(f"{sum(counts.values())} synthetic patients selected.")
    dates, ages = st.columns(2)
    start = dates.date_input("First visit date", value=date.today())
    age_min, age_max = ages.slider("Patient age range", 18, 95, (45, 85))
    add_follow_up = st.checkbox("Include a follow-up visit", value=True)
    follow_up = st.number_input(
        "Days until follow-up", min_value=1, max_value=365, value=config["template"]["default_follow_up_days"],
        help="Synthetic spacing for testing the timeline.",
    ) if add_follow_up else None
    st.caption("The initial consultation is billed under GOÄ. Optional follow-up visits are included in the clinical dataset.")
    seed_text = st.text_input("Cohort seed (optional)") if mode == "rule-based" else ""
    formats = {"PDF": ("pdf",), "JSON": ("json",), "PDF + JSON": ("pdf", "json")}
    export = st.radio("Cohort invoice format", list(formats), index=2, horizontal=True)

    if st.button("Generate cohort", type="primary"):
        st.session_state.pop(state_key, None)
        try:
            seed = int(seed_text) if seed_text.strip() else None
            cohort = Cohort(config, counts, follow_up)
            client = client_from_env() if mode == "llm" else None
            with st.spinner("Building patient records and validating invoices…"):
                st.session_state[state_key] = run_batch(
                    mode=mode,
                    scenario_id=cohort.assignment[0],
                    user_request="Generate the selected synthetic outpatient consultation.",
                    count=sum(counts.values()),
                    period_start=start,
                    period_end=start,
                    age_min=age_min,
                    age_max=age_max,
                    seed=seed,
                    catalog=catalog,
                    library=library,
                    output_root=ROOT / "output",
                    client=client,
                    model_name=os.environ.get("OPENAI_MODEL") if client else None,
                    export_formats=formats[export],
                    cohort=cohort,
                )
        except (ValueError, PlanRejected, ValidationError, LLMGenerationError, LLMUnavailable) as exc:
            st.error(str(exc))
            if getattr(exc, "quality", None):
                _show_quality(exc.quality)

    report = st.session_state.get(state_key)
    if not report:
        return
    summary = report["cohort"]
    patient_metric, condition_metric, visit_metric = st.columns(3)
    patient_metric.metric("Patients", summary["patients"])
    condition_metric.metric("Documented conditions", summary["conditions"])
    visit_metric.metric("Visits", summary["encounters"])
    st.write({config["groups"][group]["label"]: count for group, count in summary["by_group"].items()})
    if report["seed"] is not None:
        st.caption(f"Seed: {report['seed']}")
    _show_quality(report["quality"])
    _show_coverage(report)
    run_dir = Path(report["run_dir"])
    dataset, invoices, validation = st.columns(3)
    dataset.download_button("Download cohort JSON", (run_dir / summary["file"]).read_bytes(),
                            file_name="cohort.json", mime="application/json")
    invoices.download_button("Download invoices ZIP", _zip_run(run_dir),
                             file_name=f"{run_dir.name}.zip", mime="application/zip")
    validation.download_button("Download validation report", (run_dir / "report.json").read_bytes(),
                               file_name="report.json", mime="application/json")


def specialty_options(catalog, library, modules):
    invoices = {}
    for scenario in library.scenarios:
        name = scenario.specialty or catalog.specialty
        label = library.specialty_labels.get(name, name)
        invoices.setdefault(label, []).append(scenario.id)

    areas = {
        key: tuple(dict.fromkeys(modules["modules"][module]["specialty"] for module in group["modules"]))
        for key, group in modules["groups"].items()
    }
    cohorts = {}
    for names in areas.values():
        label = " + ".join([names[0], *(name.lower() for name in names[1:])])
        cohorts[label] = tuple(key for key, members in areas.items() if set(members) <= set(names))
    return invoices, cohorts


def main() -> None:
    _load_env()
    st.set_page_config(page_title="Synthetic GOÄ invoices", layout="wide")
    st.html("""<style>
        .stMainBlockContainer {max-width: 1080px; padding-top: 2rem;}
        .studio-header {background:#123a46; color:white; padding:1.6rem 2rem; border-radius:16px;
          border-left:7px solid #53c9ad; margin-bottom:.3rem;}
        .studio-header h1 {color:white; font-size:clamp(1.7rem,4vw,2.7rem); padding:0; letter-spacing:-.03em;}
        .studio-header p {color:#dcf4ed; margin:.45rem 0 0;}
        [data-testid="stForm"] {border-radius:16px; padding:1.2rem;}
        [data-testid="stBaseButton-primaryFormSubmit"] {background:#126858; border-color:#126858;}
        </style><header class="studio-header"><h1>Генератор счетов GOÄ</h1>
        <p>Синтетические медицинские счета в PDF и эталонная разметка в JSON для обучения моделей.</p></header>""")

    catalog = load_catalog(ROOT / "data" / "service_catalog.json")
    library = load_scenarios(ROOT / "data" / "demo_scenarios.json")
    llm_ready = bool(os.environ.get("OPENAI_API_KEY", "").strip() and os.environ.get("OPENAI_MODEL", "").strip())

    random_option = "Default · Random across specialties"
    invoice_specialties, cohort_specialties = specialty_options(catalog, library, load_outpatient_modules())
    specialties = list(dict.fromkeys([*invoice_specialties, *cohort_specialties]))
    workspaces = {"Основной генератор": "Training dataset", "Библиотека случаев": "Library", "Партии и качество": "Quality", "Документы": "Documents", "Оценка строк счёта": "Line evaluation", "История оценок": "Scores", "Счета по специальности": "By specialty",
                  "Точное число процедур": "Exact service counts", "Повторные визиты пациента": "Patient timelines",
                  "Повторить сохранённую конфигурацию": "Replay saved recipe", "Проверить архив": "Verify invoice ZIP"}
    selected = st.selectbox("Рабочий раздел", list(workspaces), key="workspace")
    primary = st.container()
    design = workspaces[selected]
    if design == "Library":
        profiles = case_profiles(catalog, library, training_offerings(catalog, library))
        st.subheader("Библиотека случаев")
        st.caption("Дни отсчитываются от первого визита. У хирургических профилей показаны возможные дни и услуги.")
        area = st.multiselect("Специальности", sorted({p["specialty"] for p in profiles.values()}))
        kind = st.radio("Тип визитов", ["Все","Один визит","Повторные визиты","Хирургия"], horizontal=True)
        visible = {k:p for k,p in profiles.items() if (not area or p["specialty"] in area)
                   and (kind=="Все" or kind=="Один визит" and len(p["days"])==1
                        or kind=="Повторные визиты" and len(p["days"])>1 or kind=="Хирургия" and p.get("surgery"))}
        if visible:
            key = st.selectbox("Профиль", list(visible), format_func=lambda k: visible[k]["title"])
            profile = visible[key]
            st.write(profile.get("description",profile["title"]))
            st.caption(f"{key} · {profile['specialty']} · дни {profile['days']}")
            def start_from_profile():
                st.session_state["workspace"] = "Основной генератор"
                st.session_state["batch_cases"] = [key]
            st.button("Создать партию с этим случаем", on_click=start_from_profile)
            if profile.get("visits"):
                st.dataframe([{"День": v["day"], **line} for v in profile["visits"] for line in v["services"]])
                demo = ROOT/"examples/visit-batch"
                if (demo/"report.json").is_file():
                    item = next((r for r in _report(demo/"report.json")["invoices"] if r["scenario"]==key), None)
                    if item is None:
                        return
                    with st.expander("Открыть готовый PDF и эталон"):
                        left,right = st.columns(2)
                        left.pdf(str(demo/"pairs"/item["files"]["pdf"]), height=480)
                        right.json(json.loads((demo/"pairs"/item["files"]["json"]).read_bytes()))
            else:
                st.write("Коды профиля · " + ", ".join(profile["codes"]))
        else:
            st.info("Под выбранные условия нет профилей.")
        return
    if design == "Scores":
        from invoice_gen.line_evaluation_ui import show_history
        show_history(ROOT/"output")
        return
    if design in {"Quality","Documents"}:
        folder = _pick_batch()
        if folder:
            report = dict(_report(folder/"report.json"), run_dir=str(folder))
            if design == "Quality":
                _quality_page(folder, report, catalog)
            else:
                _training_results(report)
        return
    if design == "Line evaluation":
        from invoice_gen.line_evaluation_ui import show_line_evaluation
        with primary:
            show_line_evaluation()
        return
    if design == "Training dataset":
        with primary:
            dashboard = st.container()
            _training_builder(catalog, library, llm_ready)
            with dashboard:
                _dashboard()
        return
    if design == "Patient timelines":
        _timeline_builder(catalog, library)
        return
    if design == "Verify invoice ZIP":
        _verify_download()
        return
    if design == "Replay saved recipe":
        _replay_recipe(catalog, library)
        return
    target_mode = design == "Exact service counts"
    specialty = "Exact service counts" if target_mode else st.selectbox("Specialty", [random_option, *specialties])
    show_cohort = specialty in cohort_specialties
    if show_cohort and specialty in invoice_specialties:
        show_cohort = st.radio("Dataset", ["Invoices", "Linked patient cohort"]) == "Linked patient cohort"
    if show_cohort:
        _show_cohort(catalog, library, llm_ready=llm_ready, specialty=specialty,
                     group_ids=cohort_specialties[specialty])
        return
    random_scenarios = specialty == random_option
    state_key = f"invoice_report_{specialty}"

    def scenario_label(item: str) -> str:
        scenario = library.by_id(item)
        return f"{scenario.specialty or catalog.specialty} · {scenario.label}"

    user_request = "Synthetic outpatient case for a private GOÄ invoice."
    selected_ids = []
    targets = {}
    if target_mode:
        profiles = diagnostic_profiles_by_code(library)
        offerings = catalog.by_code()
        st.caption("Choose the primary procedure for each independent diagnostic invoice. A separate consultation can be included below.")
        def service_label(code):
            scenario = library.by_id(profiles[code])
            area = library.specialty_labels.get(scenario.specialty, scenario.specialty)
            return f"{code} · {area} · {offerings[code].description}"
        examples = [c for c in ("651", "605", "1409") if c in profiles]
        selected_codes = st.multiselect("Target GOÄ procedures", sorted(profiles, key=int),
                                        default=examples, format_func=service_label)
        for code in selected_codes:
            targets[code] = st.number_input(f"Invoices with GOÄ {code}", 1, 100, 2, key=f"target_{code}")
        st.write(f"Requested batch: **{sum(targets.values())} invoices** across {len(targets)} procedures.")
    elif random_scenarios:
        st.caption("Each run draws from all configured specialties and patient groups eligible for the selected service period.")
    else:
        available_ids = invoice_specialties[specialty]
        selected_ids = st.multiselect(
            "Scenarios", available_ids, default=available_ids,
            format_func=scenario_label, max_selections=10,
        )
        if len(selected_ids) == 1:
            st.info(library.by_id(selected_ids[0]).note)
        if any(library.by_id(key).allowed_codes().intersection(ent_rules()["services"]) for key in selected_ids):
            st.caption("Audiometry profiles bill each examination once, including bilateral testing. The demo limits the examination factor to 1.8. Test findings and clinical indications are outside its scope.")
    if not target_mode:
        user_request = st.text_area("Describe the synthetic case", value=user_request, height=80)
    minimum = max(1, len(selected_ids))
    st.caption("Text guides optional LLM planning. In rule-based mode the specialty, profiles and structured settings control generation.")
    start_default = date.today() - timedelta(days=60)
    period = st.date_input("Service period", value=(start_default, date.today()))
    age_min, age_max = st.slider("Age range used for fictional dates of birth", 18, 95, (45, 85))

    if target_mode:
        mode = "rule-based"
    elif llm_ready:
        mode = st.radio(
            "Generation mode", ["llm", "rule-based"], index=1,
            format_func=lambda item: "LLM" if item == "llm" else "Rule-based demo",
        )
    else:
        mode = "rule-based"
        st.caption("Rule-based generation is available offline. Optional LLM planning requires both OPENAI_API_KEY and OPENAI_MODEL.")

    consultation = "vary"
    if mode == "rule-based" and (target_mode or random_scenarios or any(library.by_id(key).diagnostic for key in selected_ids)):
        consultation = st.radio("Separate consultation in diagnostic visits", ["vary", "with", "without"],
                                format_func={"vary": "Vary by case", "with": "Include", "without": "Omit"}.get,
                                horizontal=True)
    limit = 10 if mode == "llm" else 100
    if target_mode:
        count = sum(targets.values())
        if not 1 <= count <= limit:
            st.warning(f"Select procedures totalling between 1 and {limit} invoices.")
    else:
        count = limit if minimum == limit else st.slider(
            "Number of invoices", minimum, limit, min(limit, 24) if random_scenarios else max(2, minimum),
        )
    seed_text = ""
    if mode == "rule-based" or random_scenarios:
        seed_text = st.text_input("Seed (optional)", help="Leave blank for a new draw. The seed is shown after generation.")

    formats = {"PDF": ("pdf",), "JSON": ("json",), "PDF + JSON": ("pdf", "json")}
    format_label = st.radio("Invoice format", list(formats), index=2, horizontal=True)
    _show_catalog(library)
    if st.button("Generate", type="primary", disabled=not 1 <= count <= limit):
        st.session_state.pop(state_key, None)
        try:
            seed = int(seed_text) if seed_text.strip() else None
        except ValueError:
            st.error("Enter a whole number for the seed.")
            return
        if not isinstance(period, tuple) or len(period) != 2:
            st.error("Choose both the start and the end of the service period.")
            return
        period_start, period_end = period
        if period_end < period_start:
            st.error("The service period ends before it starts.")
            return
        if not target_mode and not random_scenarios and not selected_ids:
            st.error("Select at least one supported scenario.")
            return
        client = None
        model_name = None
        if mode == "llm":
            try:
                client = client_from_env()
                model_name = os.environ.get("OPENAI_MODEL")
            except LLMUnavailable as exc:
                st.error(str(exc))
                return
        with st.spinner("Generating and checking invoices..."):
            try:
                report = run_batch(
                    mode=mode,
                    scenario_id=selected_ids[0] if selected_ids else library.ids()[0],
                    user_request=user_request,
                    count=count,
                    period_start=period_start,
                    period_end=period_end,
                    age_min=age_min,
                    age_max=age_max,
                    seed=seed,
                    catalog=catalog,
                    library=library,
                    output_root=ROOT / "output",
                    client=client,
                    model_name=model_name,
                    scenario_ids=selected_ids or None,
                    random_scenarios=random_scenarios,
                    diagnostic_consultation=consultation,
                    service_targets=targets if target_mode else None,
                    export_formats=formats[format_label],
                )
            except UnsupportedScenarioRequest as exc:
                st.error(str(exc))
                return
            except (LLMGenerationError, PlanRejected, ValidationError) as exc:
                st.error(str(exc))
                if getattr(exc, "quality", None):
                    _show_quality(exc.quality)
                return
            except Exception as exc:
                st.error(f"Generation stopped: {exc}")
                return
        st.session_state[state_key] = report

    report = st.session_state.get(state_key)
    if not report:
        st.caption("Generated files stay in output/. A new run gets its own folder.")
        return
    _show_invoice_results(report)


@st.cache_data(show_spinner=False, max_entries=32)
def _load_report(path, modified):
    return json.loads(path.read_bytes())


def _report(path):
    return _load_report(path, path.stat().st_mtime_ns)


def _batches():
    return sorted((p.parent for p in (ROOT/"output").glob("training-*/report.json")), reverse=True)


def _pick_batch():
    batches = _batches()
    example = ROOT/"examples/visit-batch"
    if (example/"report.json").is_file():
        batches.append(example)
    if not batches:
        st.info("Создайте первую партию в основном генераторе.")
        return None
    return st.selectbox("Сохранённая партия", batches, format_func=lambda p: p.name)


@st.cache_data(show_spinner=False, max_entries=512)
def _summary(path, modified):
    report = json.loads(path.read_bytes())
    return report["count"], sum(r["line_count"] for r in report["invoices"])


def _dashboard():
    batches = _batches()
    if not batches:
        st.info("Здесь появится статистика первой партии. Настройки демонстрации уже выбраны.")
        return
    counts = [_summary(p/"report.json",(p/"report.json").stat().st_mtime_ns) for p in batches]
    st.write(f"**{len(batches)} партий** · {sum(n for n,_ in counts):,} счетов · {sum(n for _,n in counts):,} строк услуг")
    latest = _report(batches[0]/"report.json")
    with st.expander("Последняя партия · " + batches[0].name):
        coverage = latest["coverage"]
        st.write("Специальности · " + ", ".join(coverage["specialties"]))
        st.write("Случаи · " + ", ".join(sorted({r.get("scenario","—") for r in latest["invoices"]})))
        st.write("Макеты · " + ", ".join(coverage["layouts"]))
        q = _quality(batches[0], latest)
        st.write(f"Проверено {q['checked']} пар, ошибок {len(q['errors'])}, предупреждений {len(q['warnings'])}." if q else "Полная проверка ещё не запускалась.")
    scores = sorted((ROOT/"output/evaluations").glob("*.json"), reverse=True)
    if scores:
        score = _report(score_summary_path(scores[0]))
        st.caption(f"Последняя оценка · {score['model']} · {score['batch']} · полностью совпало строк {score['exact_lines']:.1%}")
    else:
        st.caption("Сохранённых оценок моделей пока нет.")


def _quality_path(folder):
    if folder == ROOT/"examples/visit-batch":
        return ROOT/"output/example-audits/visit-batch.json"
    return folder/"quality.json"


def _quality(folder, report):
    path = _quality_path(folder)
    return _report(path) if path.exists() else report.get("quality")


def _quality_page(folder, report, catalog):
    st.subheader("Проверка качества")
    if st.button("Проверить файлы партии"):
        with st.spinner("Читаем PDF и проверяем разметку и суммы"):
            write_json(_quality_path(folder), audit_batch(folder, report, catalog))
    q = _quality(folder, report)
    if q:
        st.write(f"Проверка {q['at']} · проверено пар {q['checked']}")
        if q["errors"]:
            st.error(f"Ошибок: {len(q['errors'])}")
            st.dataframe(q["errors"])
        else:
            st.success("Ошибок при проверке файлов не обнаружено.")
        if q["warnings"]:
            st.warning("Предупреждения: " + " · ".join(q["warnings"]))
        st.download_button("Скачать проверку", json.dumps(q, ensure_ascii=False), file_name="quality.json")
    else:
        st.info("Для этой партии проверка ещё не выполнялась.")
    _distribution(report["coverage"])


def _distribution(coverage):
    if matrix := coverage.get("case_matrix"):
        st.write("**Покрытие случаев**")
        st.caption("0 — случай отсутствует, 1 — представлен единственным счётом.")
        group = st.radio("Частота случая", ["Все","Отсутствующие","Единственный пример"], horizontal=True)
        rows = [r for r in matrix if group=="Все" or r["count"]==int(group=="Единственный пример")]
        st.dataframe([{"Специальность": r["specialty"], "Случай": r["case"], "Счетов": r["count"]} for r in rows], hide_index=True)
        st.write("**Комбинации услуг по визитам**")
        st.dataframe([{"Специальность": r["specialty"], "Визиты": " → ".join(" + ".join(v) for v in r["visits"]),
                       "Счетов": r["count"]} for r in coverage["combinations"]], hide_index=True)
    st.write("**Частоты выставленных кодов GOÄ**")
    st.dataframe([{"GOÄ": k, "Строк": n} for k,n in coverage["billed_codes"].items()], hide_index=True)
    st.bar_chart(coverage["specialties"], horizontal=True)
    st.dataframe(coverage["layout_and_visit_count"], hide_index=True)


def _training_builder(catalog, library, llm_ready):
    st.subheader("Создать набор счетов")
    offerings = training_offerings(catalog, library)
    modes = ["Quick demo", "Gemini", "Local AI", "Saved plan"]
    if llm_ready:
        modes.append("Configured API")
    names = {"Quick demo": "Быстрый пример", "Gemini": "Gemini", "Local AI": "Локальный ИИ",
             "Saved plan": "Загрузить план", "Configured API": "Настроенный API"}
    mode = st.radio("Как составить набор?", modes, format_func=names.get, horizontal=True)
    if mode == "Quick demo":
        st.caption("Для первого запуска достаточно нажать «Сгенерировать счета». Этот режим работает без ИИ и ключа.")
    elif mode in {"Gemini", "Local AI", "Configured API"}:
        st.caption("Опишите набор. ИИ предложит план визитов, а программа проверит коды GOÄ и рассчитает суммы.")
    request = ""
    local_model = ""
    uploaded = None
    gemini_key = ""
    if mode in {"Gemini", "Local AI", "Configured API"}:
        request = st.text_area("Какие счета нужны?",
                               value="Составь короткие счета за один визит и более длинные счета за несколько визитов по выбранным специальностям.")
    if mode == "Gemini":
        gemini_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or ""
        if not gemini_key:
            gemini_key = st.text_input("Ключ Gemini API", type="password",
                                       help="Введите ключ для текущего сеанса или задайте GEMINI_API_KEY в .env.")
    if mode == "Local AI":
        local_model = st.text_input("Модель Ollama", value=os.getenv("TRAINING_OLLAMA_MODEL") or "qwen2.5:3b")
    if mode == "Saved plan":
        uploaded = st.file_uploader("Файл плана", type=["json"])
    preset = st.radio("Профиль партии", ["Демонстрация", "Оценка", "Свободные комбинации"], horizontal=True)
    specialties = st.multiselect("Медицинские специальности", list(offerings), default=list(offerings))
    first, second = st.columns(2)
    count = first.number_input("Количество счетов", 1, MAX_TRAINING_INVOICES, 120 if preset=="Оценка" else 24, key="count_"+preset)
    max_visits = second.number_input("Максимум визитов в счёте", 1, 8, 5)
    layouts = st.multiselect("Макеты PDF", TRAINING_LAYOUTS, default=TRAINING_LAYOUTS)
    with st.expander("Период, баланс специальностей и seed"):
        balance = st.checkbox("Поровну счетов на специальность", value=True)
        seed = st.number_input("Число для повторения генерации (seed)", 0, 2**31 - 1, 42)
        from_date = st.date_input("Начало периода", date.today() - timedelta(days=30))
        to_date = st.date_input("Конец периода", date.today())
    case_ids = None
    complex_visits = False
    if preset != "Свободные комбинации" and mode != "Saved plan":
        profiles = case_profiles(catalog, library, offerings)
        eligible = [k for k,p in profiles.items() if p["specialty"] in specialties
                    and len(p["days"]) <= max_visits and max(p["days"]) <= (to_date-from_date).days]
        difficulty = st.radio("Содержание счёта", ["Все случаи","Контроль и повторные визиты","Несколько услуг за визит","Операции с материалами"], horizontal=True)
        if difficulty == "Контроль и повторные визиты":
            eligible = [k for k in eligible if len(profiles[k]["days"]) > 1]
        elif difficulty == "Несколько услуг за визит":
            eligible = [k for k in eligible if profiles[k].get("consult") or profiles[k].get("surgery")]
        elif difficulty == "Операции с материалами":
            eligible = [k for k in eligible if profiles[k].get("surgery")]
        if "batch_cases" in st.session_state and set(st.session_state["batch_cases"]) - set(eligible):
            st.session_state["batch_cases"] = [k for k in st.session_state["batch_cases"] if k in eligible]
        st.session_state.setdefault("batch_cases", eligible)
        case_ids = st.multiselect("Случаи в партии", eligible, key="batch_cases", format_func=lambda k: profiles[k]["title"])
        with st.expander("Последовательности выбранных случаев"):
            st.dataframe([{"Профиль":profiles[k]["title"], "Дни":profiles[k]["days"],
                           "Коды":profiles[k]["codes"], "Консультация":profiles[k].get("consult")} for k in case_ids])
    elif mode == "Quick demo":
        complex_visits = st.checkbox("Добавить сложные офтальмологические визиты")
    if preset == "Свободные комбинации":
        st.caption("Для крупных партий генератор перебирает последовательности услуг. На вкладке разнообразия видно, когда комбинации начали повторяться.")
    st.caption(f"{count} счетов · {len(specialties)} специальностей · {len(layouts)} макетов · до {max_visits} визитов · seed {seed}" +
               (f" · {len(case_ids)} профилей случаев" if case_ids is not None else ""))
    submit = st.button("Сгенерировать счета", type="primary", disabled=not specialties or not layouts or case_ids == [])
    if submit:
        if mode == "Saved plan" and uploaded is None:
            st.error("Upload the plan.json from a previous training dataset.")
            return
        progress = st.progress(0, text="Готовим набор")
        try:
            if mode == "Gemini":
                select, model = gemini_training_planner(gemini_key.strip())
            elif mode == "Configured API":
                client = client_from_env()
                select, model = client.select_structured, client.model
            elif mode == "Local AI":
                if not local_model.strip():
                    raise ValueError("Enter the name of an installed Ollama model.")
                select, model = training_planner_from_env(local_model=local_model)
            else:
                select, model = None, None
            plan = read_plan(uploaded.getvalue()) if uploaded is not None else None
            st.session_state["training_report"] = run_training_dataset(
                count=count, period_start=from_date, period_end=to_date, seed=seed, max_visits=max_visits,
                catalog=catalog, library=library, output_root=ROOT / "output", specialties=specialties,
                request=request, select=select, model_name=model, plan=plan, balance_specialties=balance,
                complex_visits=complex_visits, case_ids=case_ids, document_layouts=layouts,
                progress=lambda done, total: progress.progress(done / total, text=(f"Готово {done:,} из {total:,}" if done < total else "Проверяем экспортированные PDF, разметку и архив")),
            )
        except (LLMUnavailable, PlanRejected, ValidationError, ValueError, OSError) as exc:
            st.error(str(exc))
        finally:
            progress.empty()
    if report := st.session_state.get("training_report"):
        _training_results(report)


def _training_results(report):
    coverage = report["coverage"]
    st.subheader("Готовый набор")
    st.caption(f"Режим: {report['model'] or {'rule-based': 'быстрый пример', 'saved': 'сохранённый план'}.get(report['source'], report['source'])} · seed {report['seed']} · "
               f"{report['planning_calls']} обращений к ИИ")
    first, second, third = st.columns(3)
    first.metric("Счетов с разметкой", f"{report['count']:,}")
    second.metric("Разных структур", f"{coverage['unique_structures']:,}")
    third.metric("Доля самой частой структуры", f"{coverage['largest_structure_share']:.1%}")
    if "unique_compositions_ignoring_visit_order" in coverage:
        st.caption(
            f"{coverage['unique_compositions_ignoring_visit_order']:,} составов без учёта порядка визитов. "
            f"Самая частая комбинация: {coverage['largest_composition_share_ignoring_visit_order']:.1%}."
        )
    if coverage["repeated_structures"]:
        st.caption(f"{coverage['repeated_structures']:,} счетов повторяют последовательность услуг.")
    folder = Path(report["run_dir"])
    example, diversity = st.tabs(["Счёт и разметка", "Разнообразие набора"])
    with example:
        cases = sorted({row["scenario"] for row in report["invoices"] if row.get("scenario")})
        choice = st.selectbox("Показать случай", ["Все", *cases], key=f"case_{folder.name}")
        items = [r for r in report["invoices"] if choice=="Все" or r.get("scenario")==choice]
        index = st.number_input("Показать счёт №", 1, len(items), 1,
                                key=f"example_{folder.name}_{choice}")
        item = items[index - 1]
        pair = folder / "pairs"
        pdf = pair / item["files"]["pdf"]
        label = json.loads((pair / item["files"]["json"]).read_bytes())
        st.caption(f"{item['invoice_number']} · {item['specialty']} · {item['layout']}")
        document, labels = st.columns([3, 2])
        document.pdf(str(pdf), height=480, alt="Сгенерированный медицинский счёт")
        with labels:
            st.markdown("**Эталонные значения**")
            st.write(f"Итого · {label['totals']['gross_eur']} EUR")
            st.dataframe([{"GOÄ": row["code"], "Коэффициент": row["factor"], "EUR": row["line_total_eur"]}
                          for row in label["line_items"]], hide_index=True)
            with st.expander("Посмотреть весь JSON"):
                st.json(label)
    with diversity:
        _distribution(coverage)
    st.subheader("Скачать результат")
    for label, name, mime in (
        ("Скачать счета и разметку (.zip)", "invoices.zip", "application/zip"),
        ("Отчёт о проверке", "report.json", "application/json"),
        ("План генерации", "plan.json", "application/json"),
        ("Список файлов", "manifest.jsonl", "application/jsonl"),
    ):
        st.download_button(label, data=(folder / name).read_bytes, file_name=name, mime=mime, on_click="ignore")



def _timeline_builder(catalog, library):
    st.subheader("Diagnostic visits per patient")
    st.caption("Choose the sequence and spacing for a synthetic billing dataset. Each visit produces one invoice at the simple rate. The schedule is a test parameter.")
    profiles = diagnostic_profiles_by_code(library)
    offerings = catalog.by_code()
    options = sorted(profiles, key=int)
    patients_col, visits_col = st.columns(2)
    patients = patients_col.number_input("Patients", 1, 50, 3)
    length = visits_col.number_input("Visits per patient", 2, 8, 3)
    steps = []
    defaults = ["651", "605", "1409"]
    for index in range(length):
        procedure, offset = st.columns([3, 1])
        default = defaults[index % len(defaults)]
        code = procedure.selectbox(
            f"Procedure at visit {index + 1}", options, index=options.index(default) if default in options else 0,
            format_func=lambda c: f"{c} · {offerings[c].description}",
        )
        day = offset.number_input(f"Day of visit {index + 1}", 0, 3650, index * 7, disabled=index == 0)
        steps.append(VisitStep(code=code, day_offset=day))
    period = st.date_input("Service period", (date.today() - timedelta(days=60), date.today()))
    ages = st.slider("Age at first visit", 18, 95, (45, 85))
    seed_text = st.text_input("Seed (optional)")
    formats = {"PDF + JSON": ("pdf", "json"), "PDF": ("pdf",), "JSON": ("json",)}
    output_format = st.radio("Invoice format", list(formats), horizontal=True)
    count = patients * length
    st.caption(f"{patients} patients × {length} visits = {count} invoices")
    if st.button("Generate patient timelines", type="primary"):
        st.session_state.pop("timeline_result", None)
        try:
            if len(period) != 2:
                raise ValueError("Choose both ends of the service period")
            seed = int(seed_text.strip()) if seed_text.strip() else None
            timeline = PatientTimeline(patients=patients, steps=tuple(steps))
            with st.spinner("Generating and checking linked invoices…"):
                st.session_state["timeline_result"] = run_batch(
                    mode="rule-based", scenario_id="", user_request="", count=count,
                    timeline=timeline, diagnostic_consultation="without", seed=seed,
                    period_start=period[0], period_end=period[1], age_min=ages[0], age_max=ages[1],
                    catalog=catalog, library=library, output_root=ROOT / "output",
                    export_formats=formats[output_format],
                )
        except (ValueError, ValidationError, PlanRejected) as exc:
            st.error(str(exc))
            if getattr(exc, "quality", None):
                _show_quality(exc.quality)
    if report := st.session_state.get("timeline_result"):
        _show_invoice_results(report)


def _verify_download():
    st.caption("Compare each PDF and JSON in the downloaded invoice ZIP with the SHA-256 fingerprint in its original report.")
    archive = st.file_uploader("Invoice ZIP", type=["zip"])
    report = st.file_uploader("Original validation report", type=["json"])
    if archive is None or report is None:
        return
    try:
        archive.seek(0)
        rows = verify_invoice_zip(archive, json.loads(report.getvalue()))
    except (ValueError, RuntimeError, OSError, zipfile.BadZipFile, NotImplementedError, EOFError) as exc:
        st.error(f"Could not verify these files: {exc}")
        return
    differences = [row for row in rows if row["Status"] != "Matches report"]
    if differences:
        st.error(f"{len(differences)} file entries differ from the report.")
        st.dataframe(differences, hide_index=True)
    else:
        st.success(f"All {len(rows)} invoice files match the report.")


def _replay_recipe(catalog, library):
    upload = st.file_uploader("Saved diagnostic recipe", type=["json"])
    if upload is None:
        st.caption("Generate an exact-count batch and download its recipe to repeat it here.")
        return
    try:
        recipe = DiagnosticRecipe.model_validate_json(upload.getvalue())
        st.write(f"{sum(recipe.service_targets.values())} invoices · seed {recipe.seed} · {recipe.period_start} to {recipe.period_end}")
        st.json(recipe.service_targets)
        if st.button("Replay batch", type="primary"):
            st.session_state["replayed_batch"] = recipe.generate(catalog, library, ROOT / "output")
        previous = st.session_state.get("replayed_batch")
        if previous and previous["recipe"] == recipe.model_dump(mode="json"):
            _show_invoice_results(previous)
    except (ValueError, PlanRejected, ValidationError) as exc:
        st.error(str(exc))


def _show_invoice_results(report):
    st.success(f"Mode: {report['mode']}")
    checks = report["checks"]
    columns = st.columns(4)
    columns[0].metric("Invoices exported", report["quality"]["invoices_exported"])
    columns[1].metric("Scenarios used", checks["distinct_scenarios"])
    columns[2].metric("Codes used / supported", f"{checks['distinct_goae_codes']} / {len(report['coverage']['all_profile_codes'])}")
    columns[3].metric("Different service sets", checks["distinct_service_sets"])
    selected_patient = None
    if "patient_timelines" in report:
        histories = {row["patient_id"]: row for row in report["patient_timelines"]}
        st.subheader(f"Visit history · {len(histories)} patients")
        selected_patient = st.selectbox("Inspect a patient", list(histories))
        history = histories[selected_patient]
        st.caption(f"{len(history['visits'])} visits · total billed €{history['total_eur']}")
        st.table([{"Date": visit["date"], "Specialty": visit["specialty"],
                   "Procedure": visit["services"][0]["description"], "GOÄ": visit["services"][0]["code"],
                   "Invoice": visit["invoice_id"], "EUR": visit["gross_eur"]} for visit in history["visits"]])
        st.download_button("Download all patient timelines", json.dumps(report["patient_timelines"], ensure_ascii=False, indent=2),
                           file_name="patient-timelines.json", mime="application/json")
    if "service_targets" in report:
        st.subheader("Requested and generated")
        st.download_button("Download generation recipe", json.dumps(report["recipe"], indent=2),
                           file_name="diagnostic-recipe.json", mime="application/json")
        st.dataframe([{"GOÄ": row["code"], "Requested invoices": row["requested"],
                       "Generated invoices": row["observed"]} for row in report["service_targets"]], hide_index=True)
    amounts = checks["gross_eur_summary"]
    st.caption(f"Invoice totals range from €{amounts['min']} to €{amounts['max']}. Batch total €{amounts['sum']}.")
    st.bar_chart([{"Specialty": k, "Invoices": v} for k, v in checks["invoice_counts_by_specialty"].items()], x="Specialty", y="Invoices")
    st.dataframe([{"Invoice": i["invoice_number"], "Patient": i["patient_id"], "Case": i["diagnosis"],
                   "Visits": len(i["visits"]), "Codes": ", ".join(i["codes"]), "Total EUR": float(i["gross_eur"])}
                  for i in report["invoices"]], hide_index=True)
    if report.get("seed") is not None:
        st.caption(f"Seed: {report['seed']}")
    if "quality" in report:
        _show_quality(report["quality"])
    _show_coverage(report)
    st.caption(report["seed_note"])
    st.caption(report["disclaimer"])
    st.caption("Use PDF samples to test document ingestion and JSON samples to test field mapping, totals and reproducible imports.")
    run_dir = Path(report["run_dir"])
    batch, evidence = st.columns(2)
    batch.download_button("Download invoices ZIP", data=_zip_run(run_dir), file_name=f"{run_dir.name}.zip", mime="application/zip")
    evidence.download_button("Download validation report", data=(run_dir / "report.json").read_bytes(), file_name="report.json", mime="application/json")
    if "cohort" in report:
        cohort_file = run_dir / report["cohort"]["file"]
        st.download_button("Download cohort JSON", cohort_file.read_bytes(),
                           file_name=cohort_file.name, mime="application/json")
    mime_types = {"pdf": "application/pdf", "json": "application/json"}
    cases = [{"patient_id": i["patient_id"], "birth_date": i["birth_date"], "case": i["diagnosis"],
              "visits": i["visits"], "invoice_id": i["invoice_number"]} for i in report["invoices"]]
    st.download_button("Download linked cases JSON", json.dumps(cases, ensure_ascii=False, indent=2),
                       file_name="cases.json", mime="application/json")
    inspectable = [i for i in report["invoices"] if selected_patient is None or i["patient_id"] == selected_patient]
    codes = sorted({code for i in inspectable for code in i["codes"]})
    code_filter = st.selectbox("Filter invoices by GOÄ code", [None, *codes],
                               format_func=lambda c: c or "All codes")
    matches = [i["invoice_number"] for i in inspectable if not code_filter or code_filter in i["codes"]]
    selected = st.selectbox(f"Inspect an invoice ({len(matches)} available)", matches)
    for item in report["invoices"]:
        if item["invoice_number"] != selected:
            continue
        st.dataframe(item["visits"], hide_index=True)
        st.markdown(f"### {item['invoice_number']} — {item['gross_eur']} EUR")
        st.write(item["case_summary"])
        st.write("Codes:", ", ".join(item["codes"]))
        available = [(kind, Path(item[kind])) for kind in mime_types if kind in item]
        for (kind, path), column in zip(available, st.columns(len(available)), strict=True):
            column.download_button(
                kind.upper(), data=path.read_bytes(), file_name=path.name,
                mime=mime_types[kind], key=f"{kind}-{item['invoice_number']}",
            )
        if "json" in item:
            st.json(json.loads(Path(item["json"]).read_text(encoding="utf-8")))


if __name__ == "__main__":
    main()
