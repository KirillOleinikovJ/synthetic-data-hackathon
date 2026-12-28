"""Evaluate printed number and labeled gross total without giving OCR any labels."""
import json
import re
from pathlib import Path
from invoice_gen.scans import degrade, ocr, LEVELS, ocr_command

DEMO=Path(__file__).resolve().parents[1]/"examples/university"


def check():
    rows=json.loads((DEMO/"report.json").read_bytes())["invoices"][:6]
    results=[]
    for level in LEVELS[1:4]:
        for i,row in enumerate(rows):
            pdf=(DEMO/"pairs"/row["files"]["pdf"]).read_bytes()
            blob,_=degrade(pdf,level,42+i)
            text=ocr(blob)
            id_match=re.search(r"RE-[A-Z0-9]+-[A-Z0-9]+",text)
            gross=re.search(r"Rechnungsbetrag gesamt:\s*([0-9]+,[0-9]{2})",text)
            results.append(dict(id=row["invoice_number"],layout=row["layout"],level=level,
                number=bool(id_match and id_match[0]==row["invoice_number"]),
                total=bool(gross and gross[1].replace(",",".")==row["gross"])))
            print(level,i,results[-1]["number"],results[-1]["total"],flush=True)
    (DEMO/"ocr.json").write_text(json.dumps(dict(engine=ocr_command()[0],results=results),indent=2))


if __name__=="__main__":
    check()
