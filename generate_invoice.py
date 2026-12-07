#!/usr/bin/env python3
"""Generate synthetic GOÄ invoices. LLM mode never falls back to the rule-based demo."""

from __future__ import annotations

import argparse
import os
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV_PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"


def _ensure_venv() -> None:
    if os.environ.get("VIRTUAL_ENV"):
        return
    if not VENV_PYTHON.is_file():
        return
    if Path(sys.executable).resolve() == VENV_PYTHON.resolve():
        return
    os.execv(str(VENV_PYTHON), [str(VENV_PYTHON), str(ROOT / "generate_invoice.py"), *sys.argv[1:]])


_ensure_venv()

from invoice_gen.catalog import load_catalog
from invoice_gen.llm_client import LLMGenerationError, LLMUnavailable, client_from_env
from invoice_gen.pipeline import UnsupportedScenarioRequest, run_batch
from invoice_gen.plans import PlanRejected
from invoice_gen.scenarios import load_scenarios
from invoice_gen.case_profiles import case_profiles, read_plan
from invoice_gen.training import run_training_dataset
from invoice_gen.training_plan import TrainingPlan, training_planner_from_env
from invoice_gen.validators import ValidationError


def _load_env() -> None:
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv(ROOT / ".env")


def _say(text: str) -> None:
    print(text.encode("cp1251", "replace").decode("cp1251"))


def _print_quality(quality: dict) -> None:
    for scenario_id, row in quality["by_scenario"].items():
        rate = row["pass_rate"]
        pass_rate = f"{rate:.1%}" if rate is not None else "n/a"
        _say(
            f"{scenario_id}: {row['passed']} passed, {row['failed']} failed, "
            f"{row['not_processed']} not processed ({pass_rate} of processed cases passed)."
        )
    for case in quality["cases"]:
        for issue in case["issues"]:
            attempt = f", attempt {issue['attempt']}" if "attempt" in issue else ""
            _say(f"Case {case['case_number']} ({case['scenario_id']}), {issue['stage']}{attempt}:")
            for error in issue["errors"]:
                _say(f"  - {error}")
    for name, counts in quality.get("validation_checks", {}).items():
        _say(f"{name}: {counts['passed']}/{counts['checked']} passed, {counts['failed']} failed")
    _say(quality["note"])


def main() -> int:
    _load_env()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("rule-based", "llm"), default="rule-based")
    parser.add_argument("--scenario", default="dermatochalasis_bds")
    parser.add_argument("--scenarios", default="", help="Comma-separated scenario ids for a mixed batch")
    parser.add_argument("--request")
    parser.add_argument("--count", type=int, default=1)
    parser.add_argument("--seed", type=int, default=None, help="Seed for replaying a rule-based batch")
    parser.add_argument("--period-start", default="2026-01-06")
    parser.add_argument("--period-end", default="2026-03-03")
    parser.add_argument("--age-min", type=int, default=45)
    parser.add_argument("--age-max", type=int, default=85)
    parser.add_argument("--format", choices=("pdf", "json", "both"), default="both")
    parser.add_argument("--out-dir", type=Path, default=ROOT / "output")
    parser.add_argument("--training-dataset", action="store_true", help="Export labelled PDF/JSON training pairs")
    parser.add_argument("--complex-visits", action="store_true", help="Include configured ophthalmic operations and materials in rule-based training batches")
    parser.add_argument("--balance-specialties", action="store_true", help="Give specialties in the training plan equal quotas")
    parser.add_argument("--cases", nargs="+", help="Named case IDs from data/training_cases.json or surgical profiles")
    parser.add_argument("--layouts", nargs="+", help="PDF layout IDs")
    parser.add_argument("--max-visits", type=int, default=5, help="Maximum visits per training invoice (1–8)")
    parser.add_argument("--specialties", help="Comma-separated German billing specialty names for training")
    parser.add_argument("--training-plan", type=Path, help="Reuse a training dataset's saved plan.json")
    args = parser.parse_args()

    catalog = load_catalog(ROOT / "data" / "service_catalog.json")
    library = load_scenarios(ROOT / "data" / "demo_scenarios.json")
    if args.training_dataset:
        try:
            if args.format != "both":
                raise ValueError("A training dataset exports both PDFs and JSON labels.")
            if args.training_plan and args.mode == "llm":
                raise ValueError("Use rule-based mode to replay a saved training plan.")
            select, model = training_planner_from_env() if args.mode == "llm" else (None, None)
            plan = (read_plan(args.training_plan.read_bytes())
                    if args.training_plan else None)
            report = run_training_dataset(
                count=args.count, period_start=date.fromisoformat(args.period_start),
                period_end=date.fromisoformat(args.period_end), seed=args.seed if args.seed is not None else 42,
                catalog=catalog, library=library, output_root=args.out_dir, max_visits=args.max_visits,
                age_min=args.age_min, age_max=args.age_max, request=args.request or "",
                specialties=[x.strip() for x in args.specialties.split(",")] if args.specialties else None,
                select=select, model_name=model, plan=plan, balance_specialties=args.balance_specialties,
                complex_visits=args.complex_visits, case_ids=args.cases, document_layouts=args.layouts,
            )
        except (LLMUnavailable, PlanRejected, ValidationError, ValueError, OSError) as exc:
            _say(str(exc))
            return 1
        _say(f"{report['count']} PDF/JSON pairs; {report['coverage']['unique_structures']} unique structures")
        _say(f"Run: {report['run_dir']}")
        return 0
    if args.training_plan or args.specialties:
        parser.error("--training-plan and --specialties require --training-dataset")
    client = None
    model_name = None
    if args.mode == "llm":
        try:
            client = client_from_env()
            model_name = os.environ.get("OPENAI_MODEL")
        except LLMUnavailable as exc:
            print(exc)
            print("LLM mode was not run. The rule-based demo was not substituted.")
            return 2
    try:
        report = run_batch(
            mode=args.mode,
            scenario_id=args.scenario,
            user_request=args.request if args.request is not None else "Synthetic outpatient case for a private GOÄ invoice.",
            count=args.count,
            period_start=date.fromisoformat(args.period_start),
            period_end=date.fromisoformat(args.period_end),
            age_min=args.age_min,
            age_max=args.age_max,
            seed=args.seed,
            catalog=catalog,
            library=library,
            output_root=args.out_dir,
            export_formats=("json", "pdf") if args.format == "both" else (args.format,),
            client=client,
            model_name=model_name,
            scenario_ids=[item.strip() for item in args.scenarios.split(",") if item.strip()] or None,
        )
    except (UnsupportedScenarioRequest, LLMUnavailable, LLMGenerationError, PlanRejected, ValidationError, KeyError, ValueError) as exc:
        _say(str(exc))
        if getattr(exc, "quality", None):
            _print_quality(exc.quality)
        return 1
    _say(f"Mode: {report['mode']}")
    _say(f"Run: {report['run_dir']}")
    if report["seed"] is not None:
        _say(f"Seed: {report['seed']}")
    for item in report["invoices"]:
        _say(f"{item['invoice_number']} {item['scenario_id']} {item['gross_eur']} EUR")
        for kind in report["export_formats"]:
            _say(f"  {item[kind]}")
    _print_quality(report["quality"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
