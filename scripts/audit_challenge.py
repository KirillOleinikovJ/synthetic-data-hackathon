"""Negative controls with recomputed hashes. Original files are read-only."""
import json
from hashlib import sha256
from pathlib import Path
from invoice_gen.batch_review import inspect_pair
from invoice_gen.catalog import load_catalog
from invoice_gen.diversity import diversity

ROOT=Path(__file__).resolve().parents[1]


def challenge(folder):
    catalog=load_catalog(ROOT/"data/service_catalog.json")
    rows=json.loads((folder/"report.json").read_bytes())["invoices"]
    tests={"Original":0,"Summe":0,"Datum":0,"Ziffer":0,"Anlass":0,"Name":0,"Zahlungsziel":0}
    for r in rows:
        pdf=(folder/"pairs"/r["files"]["pdf"]).read_bytes()
        raw=(folder/"pairs"/r["files"]["json"]).read_bytes()
        for test in tests:
            ref=json.loads(raw)
            if test=="Summe":
                ref["totals"]["gross_eur"]="99999.99"
            elif test=="Datum":
                ref["line_items"][0]["service_date"]="2038-01-01"
            elif test=="Ziffer":
                ref["line_items"][0]["code"]="99999"
            elif test=="Anlass":
                ref["diagnosis"]="Abweichender Anlass"
            elif test=="Name":
                ref["patient"]["full_name"]="Testperson Abweichend"
            elif test=="Zahlungsziel":
                ref["payment_due_date"]="2038-12-01"
            blob=json.dumps(ref).encode()
            row=dict(r,sha256=dict(r["sha256"],json=sha256(blob).hexdigest()))
            errors=inspect_pair(row,pdf,blob,catalog,set())
            tests[test]+=bool(errors)
    return dict(n=len(rows),errors=tests,diversity=diversity(rows))


if __name__=="__main__":
    import sys
    result=challenge(Path(sys.argv[1]))
    print(result["errors"])
    (ROOT/"examples/university/challenge.json").write_text(json.dumps(result,indent=2))
