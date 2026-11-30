import hashlib
import json
from datetime import date
from pathlib import Path
from random import Random

import pytest

import invoice_gen.pipeline as pipeline
from app import specialty_options
from invoice_gen.catalog import load_catalog
from invoice_gen.cohorts import load_outpatient_modules
from invoice_gen.rule_based import rule_based_plan
from invoice_gen.scenarios import load_scenarios


DATA = Path(__file__).resolve().parents[1] / "data"
PROFILES = DATA / "demo_scenarios.json"
CATALOG = load_catalog(DATA / "service_catalog.json")


def test_existing_seeded_plans_match_pre_migration():
    plans = (rule_based_plan(s, Random(v), variation=v).model_dump_json()
             for s in load_scenarios(PROFILES).scenarios if s.id in {
                 "dermatochalasis_bds", "entropium", "ptosis_bds", "ent_audiometry"
             } for v in range(24))
    assert hashlib.sha256("".join(plans).encode()).hexdigest() == (
        "40da228be5b9154e1eb4f9cf008ce5c93a29b80caa5150222f1ef327cf920631"
    )


def new_profile(tmp_path):
    config = json.loads(PROFILES.read_text("utf8"))
    profile = dict(config["scenarios"][-1], id="fixture", specialty="Test specialty")
    config["scenarios"].append(profile)
    path = tmp_path / "profiles.json"
    path.write_text(json.dumps(config), "utf8")
    return path


def generate(library, root):
    return pipeline.run_batch(mode="rule-based", scenario_id="fixture", user_request="test",
                              count=2, period_start=date(2026, 1, 1), period_end=date(2026, 1, 1),
                              age_min=50, age_max=60, seed=17, catalog=CATALOG, library=library,
                              output_root=root)


def test_new_config_reaches_specialty_menu_and_exports(tmp_path):
    library = load_scenarios(new_profile(tmp_path))
    invoices, _ = specialty_options(CATALOG, library, load_outpatient_modules())
    assert invoices["Test specialty"] == ["fixture"]
    result = generate(library, tmp_path / "runs")
    assert result["checks"]["invoice_counts_by_specialty"] == {"Test specialty": 2}
    assert result["checks"]["line_counts_by_code"] == {"1": 2, "1403": 2}
    assert all(Path(row[k]).is_file() for row in result["invoices"] for k in ("pdf", "json"))


@pytest.mark.parametrize("change", [
    {"code": "unknown"}, {"day": 12}, {"factor": "9.9"},
])
def test_invalid_steps_are_rejected_at_load(tmp_path, change):
    path = new_profile(tmp_path)
    config = json.loads(path.read_text("utf8"))
    config["scenarios"][-1]["event_steps"][0]["choices"][0].update(change)
    path.write_text(json.dumps(config), "utf8")
    with pytest.raises(ValueError):
        load_scenarios(path)


def test_duplicate_invoice_blocks_whole_export(tmp_path, monkeypatch):
    original = pipeline.assemble_invoice
    def repeated_number(*args, **kwargs):
        invoice = original(*args, **kwargs)
        return invoice.model_copy(update={"invoice_number": "duplicate"})
    monkeypatch.setattr(pipeline, "assemble_invoice", repeated_number)
    root = tmp_path / "runs"
    with pytest.raises(pipeline.ValidationError) as error:
        generate(load_scenarios(new_profile(tmp_path)), root)
    assert error.value.quality["validation_checks"]["batch_links"]["failed"] == 1
    assert error.value.quality["invoices_exported"] == 0
    assert not root.exists()
