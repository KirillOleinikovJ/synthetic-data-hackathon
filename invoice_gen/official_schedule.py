"""Reference data for checking billed positions against the published Anlage."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from invoice_gen.models import Invoice
from invoice_gen.pricing import einfachsatz_from_points

SCHEDULE = Path(__file__).resolve().parents[1] / "data" / "goae_schedule.json"


@lru_cache(maxsize=1)
def official_schedule() -> dict:
    schedule = json.loads(SCHEDULE.read_text(encoding="utf-8"))
    schedule["by_code"] = {entry["code"]: entry for entry in schedule["services"]}
    return schedule


def check_official_positions(invoice: Invoice) -> list[str]:
    by_code = official_schedule()["by_code"]
    errors = []
    for line in invoice.line_items:
        entry = by_code.get(line.code)
        if entry is None or entry["points"] is None:
            errors.append(f"GOÄ {line.code} has no directly stated points in the imported Anlage")
            continue
        expected = einfachsatz_from_points(entry["points"])
        if line.einfachsatz_eur != expected:
            errors.append(f"GOÄ {line.code} uses base amount {line.einfachsatz_eur}, expected {expected} from Anlage points")
    return errors
