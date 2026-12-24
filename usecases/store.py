"""Publish complete runs by atomic rename on the same volume."""
import csv
import hashlib
import json
from collections import Counter
from datetime import datetime,timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
from zipfile import ZipFile, ZIP_DEFLATED

from .engine import generate, validate, structure
from .render import render
from .spec import Plan


def dump(data):
    return json.dumps(data,ensure_ascii=False,indent=2).encode()


def sample(plan,n=5):
    for i in range(1,min(plan.count,n)+1):
        row=generate(plan,i)
        yield row,render(plan.spec,row)[0] if plan.spec.layouts else None


def run(plan: Plan,root: Path,progress=None,usage=None):
    plan=Plan.model_validate_json(plan.model_dump_json())
    spec=plan.spec
    root.mkdir(exist_ok=True,parents=True)
    now=datetime.now(timezone.utc)
    target=root/f"documents-{now:%Y%m%d-%H%M%S}-{uuid4().hex[:8]}"
    shapes=Counter()
    layouts=Counter()
    presence=Counter()
    categories={f.label:Counter() for f in spec.fields if f.kind=="Auswahl"}
    with TemporaryDirectory(dir=root) as tmp:
        folder=Path(tmp)/"run"
        pairs=folder/"pairs"
        pairs.mkdir(parents=True)
        (folder/"plan.json").write_text(plan.model_dump_json(indent=2),encoding="utf-8")
        headers=["id","synthetic",*[f.label for f in spec.fields]]
        if spec.document_type=="Rechnung":
            headers+=["items","totals"]
        with (folder/"manifest.jsonl").open("w",encoding="utf-8") as manifest, (folder/"data.csv").open("w",encoding="utf-8-sig",newline="") as table:
            writer=csv.DictWriter(table,headers,delimiter=";")
            writer.writeheader()
            for index in range(1,plan.count+1):
                row=generate(plan,index)
                ident=row["id"]
                files={"json":dump(row)}
                if "PDF" in spec.formats:
                    files["pdf"],coords=render(spec,row)
                    files["positions.json"]=dump(coords)
                    layouts[row["layout"]]+=1
                hashes={}
                for suffix,blob in files.items():
                    path=pairs/f"{ident}.{suffix}"
                    path.write_bytes(blob)
                    check=path.read_bytes()
                    if check!=blob:
                        raise ValueError(f"Die Datei {path.name} ist beschädigt.")
                    hashes[path.name]=hashlib.sha256(check).hexdigest()
                    if suffix=="json":
                        validate(plan,json.loads(check),index)
                manifest.write(json.dumps(dict(id=ident,sha256=hashes))+"\n")
                writer.writerow({k:json.dumps(row[k],ensure_ascii=False) if k in ("items","totals") else row.get(k,"") for k in headers})
                shapes[structure(spec,row)]+=1
                presence.update(f.label for f in spec.fields if f.label in row)
                for key in categories:
                    if key in row:
                        categories[key][row[key]]+=1
                if progress and (index%20==0 or index==plan.count):
                    progress(index,plan.count)
        if "CSV" not in spec.formats:
            (folder/"data.csv").unlink()
        else:
            with (folder/"data.csv").open(encoding="utf-8-sig",newline="") as file:
                reader=csv.DictReader(file,delimiter=";")
                count=0
                for count,record in enumerate(reader,1):
                    ref=json.loads((pairs/f"DOC-{count:06d}.json").read_bytes())
                    for key in headers:
                        v=ref.get(key,"")
                        if record[key]!=(json.dumps(v,ensure_ascii=False) if isinstance(v,(dict,list)) else str(v)):
                            raise ValueError("Die Tabelle weicht von der JSON-Referenz ab.")
                if count!=plan.count:
                    raise ValueError("Die Tabelle ist unvollständig.")
        report=dict(name=spec.name,spec_id=spec.id,created=now.isoformat(),count=plan.count,
                    unique=len(shapes),duplicates=plan.count-len(shapes),layouts=layouts,fields=presence,
                    distributions=categories,missing=[f.label for f in spec.fields if f.label not in presence],
                    errors=[],usage=usage,checks={"Pflichtfelder und Datentypen":plan.count,
                    "Dateizuordnung und JSON":plan.count,"PDF-Text und Referenz":plan.count if layouts else None,
                    "CSV und Referenz":plan.count if "CSV" in spec.formats else None,
                    "Positionen, Steuer und Gesamtbetrag":plan.count if spec.document_type=="Rechnung" else None,
                    "Feldbeziehungen":plan.count if any(f.condition or f.source for f in spec.fields) else None,
                    "Rechtliche oder medizinische Prüfung":None})
        (folder/"report.json").write_bytes(dump(report))
        with ZipFile(folder/"dataset.zip","w",ZIP_DEFLATED) as archive:
            for path in folder.rglob("*"):
                if path.is_file() and path.name!="dataset.zip":
                    archive.write(path,path.relative_to(folder))
        with ZipFile(folder/"dataset.zip") as archive:
            if archive.testzip() is not None:
                raise ValueError("Die Archivprüfung ist fehlgeschlagen.")
        folder.rename(target)
    return target
