from datetime import date
from decimal import Decimal
from pathlib import Path
import json

import pytest

from invoice_gen.catalog import load_catalog
from invoice_gen.llm_client import LLMGenerationError
from invoice_gen.models import Invoice
from invoice_gen.pipeline import run_batch
from invoice_gen.scenarios import load_scenarios
from invoice_gen.validators import check_goae_constraints

ROOT = Path(__file__).resolve().parents[1]
CATALOG = load_catalog(ROOT / "data/service_catalog.json")
LIBRARY = load_scenarios(ROOT / "data/demo_scenarios.json")
SPEECH = "ent_speech_audiometry"


def batch(root, **options):
    args = dict(mode="rule-based", scenario_id=SPEECH, user_request="Sprachaudiometrie",
                count=1, period_start=date(2026, 10, 1), period_end=date(2026, 10, 1),
                age_min=25, age_max=70, seed=42, catalog=CATALOG, library=LIBRARY,
                output_root=root)
    return run_batch(**(args | options))


def test_mixed_ent_coverage_replay_and_export(tmp_path):
    args = dict(count=4, scenario_ids=[SPEECH, "ent_audiometry"])
    first, replay = (batch(tmp_path, **args) for _ in range(2))
    assert first["coverage"]["configured_codes"] == first["coverage"]["used_codes"] == ["1", "1403", "1404"]
    assert first["coverage"]["service_sets"] == [
        {"codes": ["1404"], "invoices": 2}, {"codes": ["1", "1403"], "invoices": 2}]
    assert first["audiometry_rules"]["source_build"] == first["official_schedule"]["xml_build"]
    assert first["quality"]["invoices_exported"] == 4
    for a, b in zip(first["invoices"], replay["invoices"], strict=True):
        for kind in ("pdf", "json"):
            assert Path(a[kind]).read_bytes() == Path(b[kind]).read_bytes()
    assert first["invoices"][0]["gross_eur"] == "16.58"


def test_speech_constraints(tmp_path):
    invoice = Invoice.model_validate_json(Path(batch(tmp_path)["invoices"][0]["json"]).read_bytes())
    row = invoice.line_items[0]
    invoice.line_items[0] = row.model_copy(update={"factor": Decimal("2.6"), "quantity": Decimal(2)})
    invoice.line_items.append(row.model_copy(update={"code": "1400"}))
    errors = " ".join(check_goae_constraints(invoice, CATALOG))
    for phrase in ["exceeds max", "line-specific justification", "one charge", "excludes"]:
        assert phrase in errors


class Selector:
    def __init__(self, response):
        self.response = response

    def select_variant(self, messages):
        choices = json.loads(messages[1]["content"])["choices"]
        assert choices[0]["services"][0]["code"] == "1404"
        return self.response


@pytest.mark.parametrize("response", [{"variant": 9}, {"variant": None}, {"variant": 0, "factor": 3}])
def test_llm_cannot_change_billing_or_choose_unknown_variant(tmp_path, response):
    with pytest.raises(LLMGenerationError) as exc:
        batch(tmp_path, mode="llm", client=Selector(response))
    assert exc.value.quality["rejected_cases"] == 1
    assert exc.value.quality["issues_by_stage"] == {"llm_schema": 3}
    assert not list(tmp_path.iterdir())


def test_llm_only_selects_python_plan(tmp_path):
    result = batch(tmp_path, mode="llm", client=Selector({"variant": 0}))
    assert result["invoices"][0]["codes"] == ["1404"]
    assert result["invoices"][0]["gross_eur"] == "16.58"
