"""Run from project root with python -m scripts.measure_demo COUNT."""
import argparse
import json
import sys
import time
from pathlib import Path
from datetime import date
from invoice_gen.training import run_training_dataset,training_offerings
from invoice_gen.catalog import load_catalog
from invoice_gen.scenarios import load_scenarios
from invoice_gen.studio import distribute
from invoice_gen.export_pdf import ALL_LAYOUTS


def peak():
    if sys.platform=="win32":
        import ctypes as c
        counters=(c.c_size_t*12)()
        counters[0]=c.sizeof(counters)
        if c.windll.psapi.GetProcessMemoryInfo(c.c_void_p(-1),c.byref(counters),c.sizeof(counters)):
            return counters[1] / 1048576
    return None


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("count",type=int)
    parser.add_argument("--workers",type=int,default=1)
    args=parser.parse_args()
    c=load_catalog(Path("data/service_catalog.json"))
    lib=load_scenarios(Path("data/demo_scenarios.json"))
    start=time.perf_counter()
    report=run_training_dataset(count=args.count,sampling="legacy",workers=args.workers,seed=42,period_start=date(2025,1,1),period_end=date(2025,2,1),
        catalog=c,library=lib,output_root=Path("output"),document_layouts=list(ALL_LAYOUTS),
        quotas=distribute(args.count,list(training_offerings(c,lib))))
    print(json.dumps(dict(count=args.count,timing=report["timing"],seconds=round(time.perf_counter()-start,2),peak_mib=round(peak(),2) if peak() else None,
        structures=report["coverage"]["unique_structures"],codes=len(report["coverage"]["billed_codes"]),
        scenarios=len(report["coverage"]["cases"]),checked=report["quality"]["checked"],folder=report["run_dir"])))


if __name__=="__main__":
    main()
