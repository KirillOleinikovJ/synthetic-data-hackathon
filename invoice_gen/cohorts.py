"""Compose a synthetic outpatient cohort from versioned condition modules."""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass, replace
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from invoice_gen.models import Invoice
from invoice_gen.scenarios import DemoScenario, EventChoice, EventStep, ScenarioLibrary

MODULE_PATH = Path(__file__).resolve().parents[1] / "data" / "outpatient_modules.json"


def load_outpatient_modules() -> dict:
    return json.loads(MODULE_PATH.read_text(encoding="utf-8"))


@dataclass(frozen=True)
class Cohort:
    configuration: dict
    counts: dict[str, int]
    follow_up_days: int | None

    def __post_init__(self) -> None:
        if set(self.counts) - self.configuration["groups"].keys():
            raise ValueError("Unknown outpatient condition group")
        if any(type(count) is not int or count < 0 for count in self.counts.values()):
            raise ValueError("Patient counts must be non-negative whole numbers")
        if not 1 <= sum(self.counts.values()) <= 50:
            raise ValueError("Select a total of 1 to 50 patients")
        if self.follow_up_days is not None and not 1 <= self.follow_up_days <= 365:
            raise ValueError("Follow-up interval must be 1 to 365 days")

    @property
    def assignment(self) -> list[str]:
        return [group for group in self.configuration["groups"] for _ in range(self.counts.get(group, 0))]

    def condition_modules(self, group: str) -> list[dict]:
        return [self.configuration["modules"][key] for key in self.configuration["groups"][group]["modules"]]

    def invoice_library(self, base: ScenarioLibrary) -> ScenarioLibrary:
        template = self.configuration["template"]
        code = template["consultation_code"]
        scenarios = tuple(
            DemoScenario(
                id=group,
                diagnosis_id=group,
                label=" / ".join(item["label"] for item in self.condition_modules(group)),
                allowed_laterality=("not_applicable",),
                min_period_days=0,
                required_codes=(code,),
                event_steps=(EventStep(choices=(EventChoice(code=code, day=template["consultation_day"]),)),),
                one_of_codes=(),
                optional_codes=(),
                allows_suture_removal=False,
                allows_dressing=False,
                bilateral_quantity_codes=(),
                forbidden_same_day=(),
                materials=(),
                roles={code: "consult"},
                factors={code: (Decimal(template["factor_min"]), Decimal(template["factor_max"]))},
                note=f"One synthetic outpatient consultation (GOÄ {code}). Keep the selected documented conditions.",
                specialty=template["specialty"],
                single_encounter=True,
            )
            for group in dict.fromkeys(self.assignment)
        )
        sources = [template["source"]]
        for group in dict.fromkeys(self.assignment):
            for item in self.condition_modules(group):
                sources.extend((item["coding_source"], item["clinical_source"]))
        return replace(base, scenarios=scenarios, sources=tuple(dict.fromkeys(sources)))

    def build_dataset(self, invoices: list[Invoice]) -> tuple[dict, dict]:
        if Counter(invoice.scenario_id for invoice in invoices) != Counter(self.assignment):
            raise ValueError("Invoice groups differ from the requested cohort")
        if len({invoice.patient_number for invoice in invoices}) != len(invoices):
            raise ValueError("Duplicate synthetic patient ID in cohort")
        if len({invoice.invoice_number for invoice in invoices}) != len(invoices):
            raise ValueError("Duplicate invoice ID in cohort")

        dataset = {
            "schema_version": "1.0",
            "module_version": self.configuration["version"],
            "synthetic": True,
            "patients": [],
            "conditions": [],
            "encounters": [],
        }
        condition_counts = Counter()
        for invoice in invoices:
            patient_id = invoice.patient_number
            if patient_id != invoice.patient.patient_number:
                raise ValueError(f"Patient ID differs from invoice patient {invoice.invoice_number}")
            visit_date = invoice.service_period_start
            group = invoice.scenario_id
            dataset["patients"].append({
                "id": patient_id,
                "group": group,
                "birth_date": invoice.patient.birth_date.isoformat(),
            })
            modules = self.condition_modules(group)
            condition_ids = [f"{patient_id}-{item['code']}" for item in modules]
            if len(condition_ids) != len(set(condition_ids)):
                raise ValueError(f"Duplicate condition code in group {group}")
            for identifier, item in zip(condition_ids, modules, strict=True):
                condition_counts[item["code"]] += 1
                dataset["conditions"].append({
                    "id": identifier,
                    "patient_id": patient_id,
                    "system": "ICD-10-GM",
                    "version": "2026",
                    "code": item["code"],
                    "label": item["label"],
                    "recorded_on": visit_date.isoformat(),
                    "coding_source": item["coding_source"],
                    "clinical_source": item["clinical_source"],
                })
            dataset["encounters"].append({
                "id": f"{patient_id}-V1",
                "patient_id": patient_id,
                "kind": "billed_outpatient_consultation",
                "date": visit_date.isoformat(),
                "condition_ids": condition_ids,
                "invoice_number": invoice.invoice_number,
                "service_codes": [item.code for item in invoice.line_items],
            })
            if self.follow_up_days is not None:
                dataset["encounters"].append({
                    "id": f"{patient_id}-V2",
                    "patient_id": patient_id,
                    "kind": "synthetic_follow_up",
                    "date": (visit_date + timedelta(days=self.follow_up_days)).isoformat(),
                    "condition_ids": condition_ids,
                })

        summary = {
            "module_version": self.configuration["version"],
            "patients": len(dataset["patients"]),
            "conditions": len(dataset["conditions"]),
            "encounters": len(dataset["encounters"]),
            "billed_encounters": len(invoices),
            "by_group": dict(Counter(self.assignment)),
            "by_icd10gm_code": dict(condition_counts),
            "follow_up_days": self.follow_up_days,
            "file": "cohort.json",
        }
        return dataset, summary
