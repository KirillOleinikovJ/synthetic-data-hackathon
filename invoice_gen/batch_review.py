"""Review exported documents and keep small, persistent evaluation summaries."""
import hashlib
import json
from collections import defaultdict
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


def inspect_pair(record, pdf, label, catalog, seen_patients):
    invoice = Invoice.model_validate_json(label)
    errors = validate_invoice(invoice, catalog, raise_on_error=False) + check_official_positions(invoice)
    ident = record["invoice_number"]
    if invoice.invoice_number != ident or invoice.patient_number != invoice.patient.patient_number:
        errors.append("Несовпадение идентификаторов в разметке.")
    if invoice.patient_number in seen_patients:
        errors.append("Повтор идентификатора пациента.")
    seen_patients.add(invoice.patient_number)
    visits = defaultdict(list)
    dates = {}
    for line in invoice.line_items:
        visits[line.service_date, line.encounter_id].append(line.code)
        if not line.encounter_id or dates.setdefault(line.encounter_id, line.service_date) != line.service_date:
            errors.append("Некорректная связь строки с визитом.")
    if record.get("service_codes_by_visit", list(visits.values())) != list(visits.values()):
        errors.append("Состав визитов отличается от манифеста.")
    if record["line_count"] != len(invoice.line_items) or record["specialty"] != invoice.provider.specialty or record.get("scenario",invoice.scenario_id) != invoice.scenario_id:
        errors.append("Метаданные счёта отличаются от разметки.")
    for kind, blob in (("pdf",pdf),("json",label)):
        if record["sha256"][kind] != hashlib.sha256(blob).hexdigest():
            errors.append(f"{kind}: контрольная сумма отличается.")
    reader = PdfReader(BytesIO(pdf))
    body = " ".join(page.extract_text() for page in reader.pages)
    total = f"{invoice.totals.gross_eur:.2f}".replace(".", ",") + " EUR"
    if ident not in body or "Rechnungsbetrag gesamt: " + total not in body:
        errors.append("Номер или итог PDF отличается от JSON.")
    return errors


def audit_batch(folder, report, catalog):
    errors, warnings = [], []
    patients, ids = set(), set()
    rows = report["invoices"]
    for row in rows:
        ident = row["invoice_number"]
        try:
            if ident in ids or Path(ident).name != ident:
                raise ValueError("Повтор или недопустимый номер счёта.")
            ids.add(ident)
            if row["files"] != {k: ident+"."+k for k in ("pdf","json")}:
                raise ValueError("Имена файлов не соответствуют номеру счёта.")
            pair = folder / "pairs"
            for issue in inspect_pair(row, (pair/row["files"]["pdf"]).read_bytes(),
                                      (pair/row["files"]["json"]).read_bytes(), catalog, patients):
                errors.append({"invoice": ident, "issue": issue})
        except (ValueError, KeyError, OSError, PdfReadError) as exc:
            errors.append({"invoice": ident, "issue": str(exc)})
    expected = {name for row in rows for name in row["files"].values()}
    if report["count"] != len(rows) or expected != {p.name for p in (folder/"pairs").glob("*")}:
        errors.append({"invoice": "—", "issue": "Состав каталога или число счетов отличается от отчёта."})
    try:
        with (folder/"manifest.jsonl").open(encoding="utf-8") as manifest:
            if [json.loads(line) for line in manifest] != rows:
                errors.append({"invoice":"—", "issue":"Манифест отличается от отчёта."})
        with ZipFile(folder/"invoices.zip") as archive:
            names = archive.namelist()
            if len(names) != len(expected) or set(names) != expected:
                errors.append({"invoice":"—", "issue":"Состав ZIP отличается от манифеста."})
            else:
                for row in rows:
                    for kind,name in row["files"].items():
                        if hashlib.sha256(archive.read(name)).hexdigest() != row["sha256"][kind]:
                            errors.append({"invoice":row["invoice_number"], "issue":f"ZIP: изменён {name}"})
    except (OSError, ValueError, BadZipFile, KeyError) as exc:
        errors.append({"invoice":"—", "issue":str(exc)})
    matrix = report["coverage"].get("case_matrix", [])
    if not matrix:
        warnings.append("В этом формате отчёта отсутствует матрица случаев.")
    for row in matrix:
        if row["selected"] and row["count"] < 2:
            warnings.append(f"{row['case']}: {row['count']} счетов в партии.")
    return {"checked": len(rows), "errors": errors, "warnings": warnings,
            "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix("."+uuid4().hex+".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    tmp.replace(path)


def score_summary_path(path):
    summary = path.parent/"summaries"/path.name
    return summary if summary.is_file() else path


def save_score(root, model, batch, refs, metadata, report):
    if not model.strip():
        raise ValueError("Введите название модели.")
    cohort = sorted([(ref["invoice_number"], ref, metadata.get(ref["invoice_number"],{}).get("sha256",{}).get("pdf"))
                     for ref in refs], key=lambda x:x[0])
    digest = hashlib.sha256(json.dumps(cohort, sort_keys=True, default=str).encode()).hexdigest()
    result = dict(model=model.strip(), batch=batch, cohort=digest, at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                  **report)
    path = root/"evaluations"/(datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-")+uuid4().hex[:8]+".json")
    write_json(path.parent/"summaries"/path.name, {k:v for k,v in result.items() if k not in {"rows","invoices"}})
    write_json(path, result)
    return path
