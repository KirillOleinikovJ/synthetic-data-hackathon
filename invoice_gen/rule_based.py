"""Deterministic plans inside a demo scenario. This is not an LLM."""

from __future__ import annotations

from decimal import Decimal
from random import Random

from invoice_gen.plans import CasePlan, TreatmentEvent
from invoice_gen.scenarios import DemoScenario

def rule_based_plan(scenario: DemoScenario, rng: Random, *, variation: int) -> CasePlan:
    events = []
    for step in scenario.event_steps:
        if variation % step.cycle not in step.active:
            continue
        choice = step.choices[variation % len(step.choices)]
        low, high = scenario.factor_bounds(choice.code)
        factor = choice.factor or max(low, min(Decimal("2.3"), high))
        events.append(TreatmentEvent(
            day_offset=choice.day, encounter_id=f"d{choice.day}", code=choice.code,
            factor=factor, factor_justification=choice.justification,
        ))
    materials = [scenario.materials[variation % len(scenario.materials)]] if scenario.materials else []
    if len(scenario.materials) > 1 and variation % 2 == 0:
        materials.append(scenario.materials[1])
    laterality = scenario.allowed_laterality[variation % len(scenario.allowed_laterality)]
    summary = f"Rule-based demo for {scenario.label}."
    if scenario.optional_codes:
        summary += " Optional codes vary with the seed."
    return CasePlan(
        diagnosis_id=scenario.diagnosis_id,
        laterality=laterality,
        case_summary=summary,
        events=events,
        materials=materials,
    )
