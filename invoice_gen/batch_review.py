"""Review exported documents and keep small, persistent evaluation summaries."""
import hashlib
import json
import re
from collections import Counter, defaultdict
from itertools import zip_longest
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from uuid import uuid4
from zipfile import BadZipFile, ZipFile

from pypdf import PdfReader
from pypdf.errors import PdfReadError

from invoice_gen.models import Invoice
from invoice_gen.official_schedule import check_official_positions
from invoice_gen.validators import validate_invoice


# Printed headers locate the columns even when a layout changes their order.
_HEADERS = {
    "letter": ("Datum / Sitzung","Nr.","Anz.","Faktor","Betrag"),
    "practice": ("Erbracht am","GOAE","Menge","Satz","EUR"),
    "statement": ("Datum","Ziffer","Anzahl","Steigerung","Einzelbetrag"),
}


for variant in ("compact","ledger","timeline"):
    _HEADERS[variant]=("Datum","Ziffer","Menge","Faktor","Betrag")


def printed_lines(reader, layout, page_text=None):
    headers = _HEADERS[layout]
    result = []
    columns = {}
    for page in reader.pages:
        columns = {}
        cells = []
        def capture(text, cm, tm, font, size):
            if text.strip():
                cells.append((round(tm[4]), round(tm[5]), text.strip()))
        text = page.extract_text(visitor_text=capture)
        if page_text is not None:
            page_text.append(text)
        for _,header_y,t in cells:
            if t == headers[1]:
                candidate = {value:x for x,y,value in cells if y == header_y and value in headers}
                if len(candidate) == len(headers):
                    columns = candidate
                    break
        if len(columns) != len(headers):
            continue
        by_position = {(x,y):t for x,y,t in cells}
        for x,y,t in cells:
            if x != columns[headers[1]] or not re.fullmatch(r"[0-9]+",t):
                continue
            values = [by_position.get((columns[h],y),"") for h in headers]
            # Encounter identifiers occupy the second line of the date cell.
            visit = next((v for cx,cy,v in cells if cx == columns[headers[0]]
                          and 0 < y-cy <= 16), "")
            result.append((*values,visit))
    return result


def expected_lines(invoice, layout):
    fmt = {"letter":"%d.%m.%y", "practice":"%Y-%m-%d", "statement":"%d.%m.%Y"}.get(layout,"%d.%m.%Y")
    return [(line.service_date.strftime(fmt), line.code, format(line.quantity.normalize(),"f"),
             f"{line.factor:.3f}".replace(".",","), f"{line.line_total_eur:.2f}".replace(".",","),
             line.encounter_id) for line in invoice.line_items]


def inspect_pair(record, pdf, label, catalog, seen_patients, *, invoice=None, checks=None):
    invoice = invoice or Invoice.model_validate_json(label)
    checks = {} if checks is None else checks
    errors = validate_invoice(invoice, catalog, raise_on_error=False,check_results=checks)
    checks["official"]=check_official_positions(invoice)
    errors = errors + checks["official"]
    base=len(errors)
    ident = record["invoice_number"]
    if invoice.invoice_number != ident or invoice.patient_number != invoice.patient.patient_number:
        errors.append("Die Kennungen der Referenzdaten stimmen nicht überein.")
    if invoice.patient_number in seen_patients:
        errors.append("Patientenkennung mehrfach vergeben.")
    seen_patients.add(invoice.patient_number)
    visits = defaultdict(list)
    dates = {}
    for line in invoice.line_items:
        visits[line.service_date, line.encounter_id].append(line.code)
        if not line.encounter_id or dates.setdefault(line.encounter_id, line.service_date) != line.service_date:
            errors.append("Ungültige Zuordnung einer Position zu einem Besuch.")
    if record.get("service_codes_by_visit", list(visits.values())) != list(visits.values()):
        errors.append("Die Besuchsfolge weicht vom Dateiverzeichnis ab.")
    if record["line_count"] != len(invoice.line_items) or record["specialty"] != invoice.provider.specialty or record.get("scenario",invoice.scenario_id) != invoice.scenario_id:
        errors.append("Die Rechnungsdaten weichen von der Referenz ab.")
    checks["metadata"]=errors[base:]
    base=len(errors)
    for kind, blob in (("pdf",pdf),("json",label)):
        if record["sha256"][kind] != hashlib.sha256(blob).hexdigest():
            errors.append(f"{kind}: abweichende Prüfsumme.")
    checks["hash"]=errors[base:]
    base=len(errors)
    reader = PdfReader(BytesIO(pdf))
    texts=[]
    if record.get("line_audit_version")==1:
        lines=printed_lines(reader,record["layout"],texts)
    else:
        texts=[page.extract_text() for page in reader.pages]
    body=" ".join(texts)
    if record.get("line_audit_version") == 1:
        from invoice_gen.export_pdf import _t
        normalized = " ".join(body.split())
        for field, value in [
            ("Anlass",invoice.diagnosis),
            ("Patientenname",invoice.patient.full_name),
            ("Geburtsdatum","geb. "+invoice.patient.birth_date.strftime("%d.%m.%Y")),
            ("Zahlungsziel","Zahlungsfrist (Beispieldaten): "+invoice.payment_due_date.strftime("%d.%m.%Y")),
        ]:
            if " ".join(_t(value).split()) not in normalized:
                errors.append(f"{field} im PDF weicht von der JSON-Referenz ab.")
        issue_date=invoice.issue_date.strftime("%d.%m.%Y")
        if not any(prefix+issue_date in normalized for prefix in ("Ausgestellt am ","Rechnungsdatum: ")):
            errors.append("Rechnungsdatum weicht von der JSON-Referenz ab.")
        checks["printed_fields"]=errors[base:]
        base=len(errors)
        if lines != expected_lines(invoice, record["layout"]):
            errors.append("Gedruckte Positionen im PDF weichen von der JSON-Referenz ab (Datum, Ziffer, Menge, Faktor, Betrag oder Besuch).")
        checks["printed_lines"]=errors[base:]
    base=len(errors)
    total = f"{invoice.totals.gross_eur:.2f}".replace(".", ",") + " EUR"
    if ident not in body or "Rechnungsbetrag gesamt: " + total not in body:
        errors.append("Rechnungsnummer oder Gesamtbetrag weicht von der JSON-Referenz ab.")
    checks["printed_total"]=errors[base:]
    return errors


def audit_batch(folder, report, catalog, *, cancel=None, on_check=None):
    errors, warnings = [], []
    if report.get("request_mode") == "experimental":
        from invoice_gen.request_planner import experimental_catalog
        catalog = experimental_catalog(catalog)
        warnings.append("Experimenteller Datensatz. Dateien und Berechnung geprüft, Anwendbarkeit der GOÄ unbestätigt.")
    if digest := report.get("plan_sha256"):
        try:
            if hashlib.sha256((folder/"plan.json").read_bytes()).hexdigest()!=digest:
                raise ValueError("Die Prüfsumme des gespeicherten Plans hat sich geändert.")
            expected = {a["area"]:a["count"] for a in report["allocation"]["allocations"]}
            if expected != report["coverage"]["specialties"] or sum(expected.values())!=report.get("count"):
                raise ValueError("Die Verteilung weicht von den angeforderten Mengen ab.")
        except (ValueError,OSError,KeyError) as exc:
            errors.append({"invoice":"—","issue":str(exc)})
    findings=[]
    patients, ids = set(), set()
    rows = report.get("invoices")
    if (not isinstance(rows,list) or not rows or not isinstance(report.get("coverage"),dict)
            or any(not isinstance(row,dict) or not isinstance(row.get("invoice_number"),str)
                   or not isinstance(row.get("files"),dict) or not isinstance(row.get("sha256"),dict)
                   or not {"layout","specialty","line_count"} <= row.keys() for row in rows)):
        return {"checked":0, "errors":[{"invoice":"—", "issue":"Ungültiger Aufbau des Datensatzberichts."}],
                "warnings":[], "at":datetime.now(timezone.utc).isoformat(timespec="seconds")}
    evidence=defaultdict(Counter)
    for idx,row in enumerate(rows):
        if cancel and cancel():
            raise ValueError("Erstellung abgebrochen.")
        if on_check and idx%25==0:
            on_check(idx,len(rows))
        checks={}
        ident = row["invoice_number"]
        try:
            if ident in ids or Path(ident).name != ident:
                raise ValueError("Doppelte oder ungültige Rechnungsnummer.")
            ids.add(ident)
            if row["files"] != {k: ident+"."+k for k in ("pdf","json")}:
                raise ValueError("Dateinamen passen nicht zur Rechnungsnummer.")
            pair = folder / "pairs"
            raw=(pair/row["files"]["json"]).read_bytes()
            invoice=Invoice.model_validate_json(raw)
            if row.get("age_range"):
                from .medical_v2 import findings as review
                checks["profile"]=review(invoice,row)
                for finding in checks["profile"]:
                    findings.append(dict(invoice=ident,**finding))
                    errors.append({"invoice":ident,"issue":finding["message"]})
            for issue in inspect_pair(row, (pair/row["files"]["pdf"]).read_bytes(),
                                      raw, catalog, patients, invoice=invoice,checks=checks):
                errors.append({"invoice": ident, "issue": issue})
        except (ValueError, KeyError, OSError, PdfReadError, TypeError, IndexError) as exc:
            errors.append({"invoice": ident, "issue": str(exc)})
        for name,issues in checks.items():
            evidence[name]["failed" if issues else "passed"]+=1
    file_start=len(errors)
    expected = {name for row in rows for name in row["files"].values()}
    if report.get("count") != len(rows) or expected != {p.name for p in (folder/"pairs").glob("*")}:
        errors.append({"invoice": "—", "issue": "Dateibestand oder Rechnungsanzahl weicht vom Bericht ab."})
    evidence["files"]["failed" if len(errors)>file_start else "passed"]=1
    try:
        with (folder/"manifest.jsonl").open(encoding="utf-8") as manifest:
            matches=all(json.loads(line)==row for line,row in zip_longest(manifest,rows,fillvalue="null"))
            evidence["manifest"]["passed" if matches else "failed"]=1
            if not matches:
                errors.append({"invoice":"—", "issue":"Das Dateiverzeichnis weicht vom Bericht ab."})
    except (OSError,ValueError) as exc:
        evidence["manifest"]["failed"]=1
        errors.append({"invoice":"—", "issue":str(exc)})
    try:
        zip_start=len(errors)
        with ZipFile(folder/"invoices.zip") as archive:
            names = archive.namelist()
            if len(names) != len(expected) or set(names) != expected:
                errors.append({"invoice":"—", "issue":"Der ZIP-Inhalt weicht vom Dateiverzeichnis ab."})
            else:
                for row in rows:
                    for kind,name in row["files"].items():
                        if hashlib.sha256(archive.read(name)).hexdigest() != row["sha256"][kind]:
                            errors.append({"invoice":row["invoice_number"], "issue":f"ZIP: Datei verändert · {name}"})
        evidence["archive"]["failed" if len(errors)>zip_start else "passed"]=1
    except (OSError, ValueError, BadZipFile, KeyError) as exc:
        evidence["archive"]["failed"]=1
        errors.append({"invoice":"—", "issue":str(exc)})
    if any(row.get("line_audit_version") != 1 for row in rows):
        warnings.append("Älterer Datensatz ohne dokumentierte Prüfung der gedruckten Einzelpositionen.")
    counts = defaultdict(int)
    for row in rows:
        counts[row.get("scenario")] += 1
    coverage = report["coverage"]
    if "cases" in coverage and dict(counts) != coverage["cases"]:
        errors.append({"invoice":"—", "issue":"Die Fallhäufigkeiten weichen vom Dateiverzeichnis ab."})
    for item in coverage.get("missing_combinations", []):
        warnings.append(f"{item['case']}: vorgesehene Besuchsfolge fehlt · {item['visits']}")
    if all("service_codes_by_visit" in row for row in rows):
        structures = Counter((row["specialty"],tuple(tuple(v) for v in row["service_codes_by_visit"])) for row in rows)
        observed = {
            "specialties": Counter(row["specialty"] for row in rows),
            "layouts": Counter(row["layout"] for row in rows),
            "billed_codes": Counter(code for row in rows for visit in row["service_codes_by_visit"] for code in visit),
            "visits": Counter(str(len(row["service_codes_by_visit"])) for row in rows),
            "lines": Counter(str(row["line_count"]) for row in rows),
        }
        for field, counts_by_value in observed.items():
            published = {str(k):v for k,v in coverage.get(field,{}).items()}
            if published != counts_by_value:
                errors.append({"invoice":"—", "issue":f"Die Verteilung für {field} weicht vom Datensatz ab."})
        if "combinations" in coverage:
            published = {(r["specialty"],tuple(tuple(v) for v in r["visits"])):r["count"]
                         for r in coverage["combinations"]}
            if published != structures or coverage.get("unique_structures") != len(structures):
                errors.append({"invoice":"—", "issue":"Die Häufigkeiten der Besuchsfolgen stimmen nicht überein."})
    if report.get("quality_mode","Digital")!="Digital":
        try:
            with ZipFile(folder/"variants.zip") as archive:
                for r in rows:
                    name=r["files"]["pdf"]
                    digest=r["variant"]["sha256"]
                    if (hashlib.sha256((folder/"variants"/name).read_bytes()).hexdigest()!=digest or
                        hashlib.sha256(archive.read(name)).hexdigest()!=digest or
                        hashlib.sha256(archive.read(r["files"]["json"])).hexdigest()!=r["sha256"]["json"]):
                        errors.append(dict(invoice=r["invoice_number"],issue="Abweichende Scan-Dateien."))
        except (OSError,KeyError,BadZipFile,TypeError):
            errors.append(dict(invoice="—",issue="Scan-Archiv unvollständig."))
    if report.get("delivery") in {"pdf","json"}:
        kind = report["delivery"]
        try:
            with ZipFile(folder/(kind+"-only.zip")) as subset:
                names = [row["files"][kind] for row in rows]
                if sorted(names)!=sorted(subset.namelist()) or any(
                        hashlib.sha256(subset.read(name)).hexdigest()!=row["sha256"][kind] for name,row in zip(names,rows)):
                    raise ValueError("Das Teilarchiv weicht vom Dateiverzeichnis ab.")
        except (BadZipFile,ValueError,OSError) as exc:
            errors.append({"invoice":"—","issue":str(exc)})
    matrix = report["coverage"].get("case_matrix", [])
    if not matrix:
        warnings.append("Dieser Bericht enthält keine Fallmatrix.")
    for row in matrix:
        if row["count"] != counts[row["case"]]:
            errors.append({"invoice":"—", "issue":f"{row['case']}: falsche Rechnungsanzahl in der Fallmatrix."})
        if row["selected"] and row["count"] < 2:
            warnings.append(f"{row['case']}: {row['count']} Rechnung(en) im Datensatz.")
    findings.extend(dict(invoice=e["invoice"],rule="AUDIT",severity="Fehler",field="Datei oder Rechnung",
                         message=e["issue"],resolution="Quellen und Prüfsummen abgleichen.") for e in errors
                    if not any(f["message"]==e["issue"] and f["invoice"]==e["invoice"] for f in findings))
    if any(r.get("indication") for r in rows):
        findings.append(dict(rule="S00",severity="Annahme",field="Anlass",message="Synthetischer Anlass ohne klinische Bestätigung.",resolution="Fachlich prüfen."))
    findings.extend(dict(rule="W01",severity="Hinweis",field="Abdeckung",message=w,resolution="Stichprobe prüfen.") for w in warnings)
    if on_check:
        on_check(len(rows),len(rows))
    return {"evidence":dict(evidence),"findings":findings,"checked": len(rows), "errors": errors, "warnings": warnings,
            "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix("."+uuid4().hex+".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    tmp.replace(path)


def score_summary_path(path):
    summary = path.parent/"summaries"/path.name
    return summary if summary.is_file() else path


def selection_digest(refs, metadata):
    cohort = sorted([(ref["invoice_number"], ref, metadata.get(ref["invoice_number"],{}).get("sha256",{}).get("pdf"))
                     for ref in refs], key=lambda x:x[0])
    return hashlib.sha256(json.dumps(cohort, sort_keys=True, default=str).encode()).hexdigest()


def save_score(root, model, batch, refs, metadata, report):
    if not model.strip():
        raise ValueError("Bitte einen Modellnamen eingeben.")
    digest = selection_digest(refs, metadata)
    result = dict(model=model.strip(), batch=batch, cohort=digest, at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                  **report)
    path = root/"evaluations"/(datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-")+uuid4().hex[:8]+".json")
    write_json(path.parent/"summaries"/path.name, {k:v for k,v in result.items() if k not in {"rows","invoices"}})
    write_json(path, result)
    return path


def audit_historical(path,report,catalog):
    """Check the bundled legacy archive in place without extracting any files."""
    evidence=defaultdict(Counter)
    errors=[]
    patients=set()
    rows=report["invoices"]
    with ZipFile(path) as archive:
        def check(name,ok,label):
            evidence[name]["passed" if ok else "failed"]=1
            if not ok:
                errors.append(dict(invoice="—",issue=label))

        check("archive",archive.testzip() is None,"Fehler im Archiv.")
        files=[f"pairs/{r['invoice_number']}.{ext}" for r in rows for ext in ("pdf","json")]
        check("files",len(rows)==report["count"] and sorted(files)==sorted(
            x for x in archive.namelist() if x.startswith("pairs/") and not x.endswith("/")),
            "Unerwarteter Dateibestand.")
        check("manifest",[json.loads(line) for line in archive.read("manifest.jsonl").splitlines()]==rows,
              "Manifest weicht ab.")
        for row in rows:
            checks={}
            number=row["invoice_number"]
            try:
                issues=inspect_pair(row,archive.read(f"pairs/{number}.pdf"),
                    archive.read(f"pairs/{number}.json"),catalog,patients,checks=checks)
            except (ValueError, KeyError, OSError, PdfReadError, TypeError, IndexError) as exc:
                issues=[str(exc)]
            errors.extend(dict(invoice=number,issue=issue) for issue in issues)
            for name,problems in checks.items():
                evidence[name]["failed" if problems else "passed"]+=1
    return dict(checked=len(rows),errors=errors,evidence=dict(evidence),
                at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
