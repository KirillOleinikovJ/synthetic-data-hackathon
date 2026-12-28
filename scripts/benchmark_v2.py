"""Generate a fresh local benchmark and summarize it without replacing previous runs."""

import argparse
import json
from datetime import date
from pathlib import Path
from invoice_gen.analytics import analyse, baseline
from invoice_gen.catalog import load_catalog
from invoice_gen.scenarios import load_scenarios
from invoice_gen.training import run_training_dataset, training_offerings
from invoice_gen.export_pdf import ALL_LAYOUTS
from invoice_gen.studio import distribute
from invoice_gen.strategy import STRATEGIES


def generate(count, strategy, seed, workers, surgery, target=0):
    catalog = load_catalog(Path("data/service_catalog.json"))
    library = load_scenarios(Path("data/demo_scenarios.json"))
    quotas = distribute(count, list(training_offerings(catalog, library)))
    report = run_training_dataset(
        count=count,
        period_start=date(2026, 1, 1),
        period_end=date(2026, 3, 3),
        seed=seed,
        workers=workers,
        output_root=Path("output"),
        catalog=catalog,
        library=library,
        document_layouts=list(ALL_LAYOUTS),
        quotas=quotas,
        purpose="Benchmark-Datensätze",
        requirements=dict(
            count=count, quotas=quotas, minimum=1, maximum=5, dates=["2026-01-01", "2026-03-03"]
        ),
        sampling=dict(strategy=strategy, intervention_percent=surgery, target=target),
    )
    folder = Path(report["run_dir"])
    result = analyse(folder, report)
    result["baseline"] = baseline(folder)
    assert report["quality"]["checked"] == count and not report["quality"]["errors"]
    assert report["coverage"]["specialties"] == quotas and not result["extras"]["Wochenendtermine"]
    if count >= 100:
        assert all(result["fields"][k]["distinct"] > 1 for k in ("Rechnungsdatum", "Zahlungsziel"))
    (folder / "benchmark-v2.json").write_text(
        json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(folder, report["generation_seconds"], result["extras"], flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--count", type=int, default=600)
    p.add_argument("--strategy", choices=STRATEGIES, default=STRATEGIES[0])
    p.add_argument("--workers", type=int, default=1)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--surgery", type=int, default=50)
    p.add_argument("--target", type=int, default=0)
    args = p.parse_args()
    generate(args.count, args.strategy, args.seed, args.workers, args.surgery, args.target)
