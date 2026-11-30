"""Synthetic visit schedules for testing longitudinal invoice linkage."""

from datetime import date, timedelta
from random import Random

from pydantic import BaseModel, ConfigDict, Field, model_validator


class VisitStep(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)
    code: str
    day_offset: int = Field(ge=0)


class PatientTimeline(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)
    patients: int = Field(ge=1, le=50)
    steps: tuple[VisitStep, ...] = Field(min_length=2, max_length=8)

    @model_validator(mode="after")
    def check_sequence(self):
        offsets = [step.day_offset for step in self.steps]
        if offsets[0] != 0 or offsets != sorted(set(offsets)):
            raise ValueError("Start on day zero and choose a later day for each subsequent visit")
        if self.patients * len(offsets) > 100:
            raise ValueError("A timeline batch supports up to 100 invoices")
        return self

    def schedule(self, start: date, end: date, seed: int):
        slack = (end - start).days - self.steps[-1].day_offset
        if slack < 0:
            raise ValueError("The selected period is too short for the last visit")
        rng = Random(f"timeline-starts:{seed}")
        dates = []
        for _ in range(self.patients):
            first_date = start + timedelta(days=rng.randrange(slack + 1))
            dates.extend(first_date + timedelta(days=step.day_offset) for step in self.steps)
        return dates
