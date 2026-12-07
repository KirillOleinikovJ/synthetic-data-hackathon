import json
from datetime import date
from pathlib import Path

from invoice_gen.catalog import load_catalog
from invoice_gen.scenarios import load_scenarios
from invoice_gen.training import run_training_dataset


def test_operations_keep_same_visit_services_and_materials(tmp_path):
    root = Path(__file__).resolve().parents[1]
    catalog = load_catalog(root / "data/service_catalog.json")
    report = run_training_dataset(count=12, specialties=[catalog.specialty], complex_visits=True,
        period_start=date(2026, 9, 1), period_end=date(2026, 10, 1), seed=12,
        catalog=catalog, library=load_scenarios(root / "data/demo_scenarios.json"), output_root=tmp_path)
    complex_rows = [r for r in report["invoices"] if r["primary_codes_by_visit"] is None]
    assert len(complex_rows) == report["complex_pathway_invoices"] == 6
    for row in complex_rows:
        assert max(map(len, row["service_codes_by_visit"])) >= 3
        record = json.loads((Path(report["run_dir"]) / "pairs" / row["files"]["json"]).read_bytes())
        assert record["materials"]
