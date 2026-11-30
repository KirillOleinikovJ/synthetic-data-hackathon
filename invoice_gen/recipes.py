"""Portable settings for reproducible diagnostic batches."""

from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from invoice_gen.official_schedule import official_schedule


class DiagnosticRecipe(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    schema_version: Literal["diagnostic-batch-v1"]
    catalog_version: str
    generation_version: str
    tariff_sha256: str
    service_targets: dict[str, int]
    seed: int
    period_start: date
    period_end: date
    age_min: int = Field(ge=18, le=120)
    age_max: int = Field(ge=18, le=120)
    diagnostic_consultation: Literal["vary", "with", "without"]
    export_formats: tuple[Literal["json", "pdf"], ...]

    @model_validator(mode="after")
    def check_settings(self):
        if not self.service_targets or any(n < 1 for n in self.service_targets.values()) or sum(self.service_targets.values()) > 100:
            raise ValueError("Select a total of 1 to 100 diagnostic invoices")
        if self.period_start > self.period_end or self.age_min > self.age_max:
            raise ValueError("The service period or age range is reversed")
        if not self.export_formats or len(set(self.export_formats)) != len(self.export_formats):
            raise ValueError("Choose PDF, JSON or both once")
        return self

    def generate(self, catalog, library, output_root: Path):
        from invoice_gen.pipeline import run_batch

        if (self.catalog_version != library.catalog_version or self.generation_version != library.generation_version
                or self.tariff_sha256 != official_schedule()["source"]["sha256"]):
            raise ValueError("This recipe belongs to a different catalog, generator or tariff snapshot")
        settings = self.model_dump(exclude={"schema_version", "catalog_version", "generation_version", "tariff_sha256"})
        return run_batch(mode="rule-based", scenario_id="", user_request="",
                         count=sum(self.service_targets.values()), catalog=catalog,
                         library=library, output_root=output_root, **settings)
