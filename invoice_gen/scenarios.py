from __future__ import annotations

import json
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, model_validator


class EventChoice(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    code: str
    day: int = Field(ge=0, le=180)
    factor: Decimal | None = Field(default=None, gt=0)
    justification: str | None = None


class EventStep(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    choices: tuple[EventChoice, ...] = Field(min_length=1)
    cycle: int = Field(default=1, ge=1)
    active: tuple[int, ...] = (0,)

    @model_validator(mode="after")
    def check_cycle(self):
        if not self.active or any(i < 0 or i >= self.cycle for i in self.active):
            raise ValueError("Event step has an unreachable or empty active phase")
        return self


@dataclass(frozen=True)
class DemoScenario:
    id: str
    diagnosis_id: str
    label: str
    allowed_laterality: tuple[str, ...]
    min_period_days: int
    required_codes: tuple[str, ...]
    one_of_codes: tuple[str, ...]
    optional_codes: tuple[str, ...]
    allows_suture_removal: bool
    allows_dressing: bool
    bilateral_quantity_codes: tuple[str, ...]
    forbidden_same_day: tuple[tuple[str, str], ...]
    materials: tuple[str, ...]
    roles: dict[str, str]
    factors: dict[str, tuple[Decimal, Decimal]]
    note: str
    event_steps: tuple[EventStep, ...]
    specialty: str | None = None
    request_aliases: tuple[str, ...] = ()
    single_encounter: bool = False
    diagnostic: bool = False

    def __post_init__(self):
        configured = set()
        for step in self.event_steps:
            for choice in step.choices:
                configured.add(choice.code)
                if choice.code not in self.roles or choice.code not in self.factors:
                    raise ValueError(f"{self.id}: missing role or factor bounds for {choice.code}")
                low, high = self.factors[choice.code]
                if low <= 0 or high < low or (choice.factor is not None and not low <= choice.factor <= high):
                    raise ValueError(f"{self.id}: invalid factor for {choice.code}")
                if choice.day > self.min_period_days:
                    raise ValueError(f"{self.id}: event outside minimum service period")
        if configured != self.allowed_codes():
            raise ValueError(f"{self.id}: event codes and allowed codes differ")

    def allowed_codes(self) -> set[str]:
        return set(self.required_codes) | set(self.one_of_codes) | set(self.optional_codes)

    def factor_bounds(self, code: str) -> tuple[Decimal, Decimal]:
        return self.factors[code]


@dataclass(frozen=True)
class ScenarioLibrary:
    catalog_version: str
    prompt_version: str
    sources: tuple[str, ...]
    disclaimer: str
    scenarios: tuple[DemoScenario, ...]

    specialty_labels: dict[str, str]
    unsupported_request_terms: tuple[str, ...]
    rule_provenance: dict
    generation_version: str

    def by_id(self, scenario_id: str) -> DemoScenario:
        for scenario in self.scenarios:
            if scenario.id == scenario_id:
                return scenario
        known = ", ".join(item.id for item in self.scenarios)
        raise KeyError(f"scenario {scenario_id!r} is not in the demo set ({known})")

    def ids(self) -> list[str]:
        return [item.id for item in self.scenarios]


def diagnostic_profile(group: dict, scope: str) -> DemoScenario:
    codes = tuple(group["codes"])
    if not codes or len(set(codes)) != len(codes) or "1" in codes:
        raise ValueError(f"Invalid diagnostic alternatives in {group['id']}")
    exams = EventStep(choices=tuple(EventChoice(code=code, day=0) for code in codes))
    consultation = EventStep(choices=(EventChoice(code="1", day=0),),
                             cycle=2 * len(codes), active=tuple(range(len(codes))))
    return DemoScenario(
        id=group["id"], diagnosis_id=group["id"], label=group["label"], specialty=group["specialty"],
        allowed_laterality=("not_applicable",), min_period_days=0, required_codes=(),
        one_of_codes=codes, optional_codes=("1",), allows_suture_removal=False,
        allows_dressing=False, bilateral_quantity_codes=(), forbidden_same_day=(), materials=(),
        roles={**dict.fromkeys(codes, "exam"), "1": "consult"},
        factors=dict.fromkeys((*codes, "1"), (Decimal("1.0"), Decimal("1.0"))),
        event_steps=(consultation, exams), note=scope, single_encounter=True, diagnostic=True,
    )


def load_scenarios(path: Path | str) -> ScenarioLibrary:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    scenarios = []
    for item in raw["scenarios"]:
        scenarios.append(
            DemoScenario(
                id=item["id"],
                event_steps=tuple(EventStep.model_validate(row) for row in item["event_steps"]),
                diagnosis_id=item["diagnosis_id"],
                label=item["label"],
                allowed_laterality=tuple(item["allowed_laterality"]),
                min_period_days=int(item["min_period_days"]),
                required_codes=tuple(item["required_codes"]),
                one_of_codes=tuple(item["one_of_codes"]),
                optional_codes=tuple(item["optional_codes"]),
                allows_suture_removal=bool(item["allows_suture_removal"]),
                allows_dressing=bool(item["allows_dressing"]),
                bilateral_quantity_codes=tuple(item["bilateral_quantity_codes"]),
                forbidden_same_day=tuple(tuple(pair) for pair in item["forbidden_same_day"]),
                materials=tuple(item["materials"]),
                roles=dict(item["roles"]),
                factors={code: (Decimal(bounds[0]), Decimal(bounds[1])) for code, bounds in item["factors"].items()},
                note=item["note"],
                specialty=item.get("specialty"),
                request_aliases=tuple(item.get("request_aliases", [])),
                single_encounter=item.get("single_encounter", False),
            )
        )
    diagnostics = raw.get("diagnostics", {})
    scenarios.extend(diagnostic_profile(group, diagnostics["scope"]) for group in diagnostics.get("groups", []))
    if len({s.id for s in scenarios}) != len(scenarios):
        raise ValueError("Duplicate scenario ID")
    return ScenarioLibrary(
        specialty_labels=raw.get("specialty_labels", {}),
        unsupported_request_terms=tuple(raw.get("unsupported_request_terms", ())),
        rule_provenance=raw["rule_provenance"],
        generation_version=raw["generation_version"],
        catalog_version=raw["catalog_version"],
        prompt_version=raw["prompt_version"],
        sources=tuple(raw["sources"]),
        disclaimer=raw["disclaimer"],
        scenarios=tuple(scenarios),
    )
