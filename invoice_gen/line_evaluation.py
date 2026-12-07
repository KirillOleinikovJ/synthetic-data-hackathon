"""Score ordered GOÄ service lines extracted from digital or scanned invoices."""
import json
import re
from collections import Counter, defaultdict
from datetime import date, datetime
from decimal import Decimal

from invoice_gen.models import Invoice

FIELDS = ("service_date", "code", "quantity", "factor", "line_total_eur")


def decode(data):
    try:
        return json.loads(data, parse_float=Decimal)
    except (ValueError, UnicodeError) as exc:
        raise ValueError(f"Некорректный JSON: {exc}") from exc


def number(value):
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        raise ValueError("ожидается десятичное число")
    text = str(value).strip().replace(",", ".")
    if not re.fullmatch(r"[+-]?[0-9]+(?:\.[0-9]+)?", text):
        raise ValueError("ожидается число без знака валюты и разделителей тысяч")
    return Decimal(text)


def normalize(field, value):
    if field == "service_date":
        if isinstance(value, date):
            return value.isoformat()
        if isinstance(value, str):
            for pattern, fmt in ((r"\d{4}-\d{2}-\d{2}", "%Y-%m-%d"), (r"\d{2}\.\d{2}\.\d{4}", "%d.%m.%Y")):
                if re.fullmatch(pattern, value.strip()):
                    return datetime.strptime(value.strip(), fmt).date().isoformat()
        raise ValueError("ожидается дата YYYY-MM-DD или DD.MM.YYYY")
    if field == "code":
        if not isinstance(value, str) or not re.fullmatch(r"[0-9]+", value.strip()):
            raise ValueError("код должен быть строкой цифр")
        return value.strip()
    return number(value)


def predictions(payload):
    docs = payload.get("invoices") if isinstance(payload, dict) and "invoices" in payload else [payload]
    if not isinstance(docs, list) or not docs:
        raise ValueError("Ожидается счёт или непустой массив invoices.")
    result = {}
    for doc in docs:
        ident = doc.get("invoice_number") if isinstance(doc, dict) else None
        if not isinstance(ident, str) or not ident.strip() or ident in result:
            raise ValueError("invoice_number должен быть непустым и уникальным.")
        if not isinstance(doc.get("line_items"), list):
            raise ValueError(f"{ident}: ожидается массив line_items.")
        rows = []
        for i, raw in enumerate(doc["line_items"], 1):
            try:
                if not isinstance(raw, dict):
                    raise ValueError("ожидается объект строки")
                row = {}
                for field in FIELDS:
                    try:
                        row[field] = normalize(field, raw[field])
                    except (KeyError, ValueError) as exc:
                        raise ValueError(f"{field}: {exc}") from exc
                for field in ("page", "row_number"):
                    if field in raw:
                        if type(raw[field]) is not int or raw[field] < 1:
                            raise ValueError(f"{field}: ожидается положительное целое")
                        row[field] = raw[field]
                if "encounter_id" in raw:
                    if not isinstance(raw["encounter_id"], str):
                        raise ValueError("encounter_id должен быть строкой")
                    row["encounter_id"] = raw["encounter_id"]
                rows.append(row)
            except ValueError as exc:
                raise ValueError(f"{ident}, строка {i}: {exc}") from exc
        if any("row_number" in r for r in rows):
            if not all("row_number" in r for r in rows) or len({"page" in r for r in rows}) > 1:
                raise ValueError(f"{ident}: укажите порядок одинаковым способом для всех строк.")
            positions = [(r.get("page", 1), r["row_number"]) for r in rows]
            if len(set(positions)) != len(positions):
                raise ValueError(f"{ident}: повторная позиция строки.")
            rows = [r for _,r in sorted(zip(positions, rows), key=lambda pair: pair[0])]
        result[ident] = rows
    return result


def differences(a, b, tolerance):
    return [f for f in FIELDS if (abs(a[f] - b[f]) > tolerance if f == "line_total_eur" else a[f] != b[f])]


def align(reference, predicted, tolerance):
    """Monotone minimum-cost alignment. Diagonal cost 2 per mismatch; gap 5."""
    n, m = len(reference), len(predicted)
    if n * m > 1_000_000:
        raise ValueError("Слишком много строк для сопоставления одного счёта.")
    moves = [bytearray(m + 1) for _ in range(n + 1)]
    previous = [5 * j for j in range(m + 1)]
    for i, a in enumerate(reference, 1):
        current = [5 * i]
        for j, b in enumerate(predicted, 1):
            errors = differences(a, b, tolerance)
            # Unrelated rows with no matching field prefer two gaps.
            substitution = 2 * len(errors) + int(len(errors) == len(FIELDS))
            costs = (previous[j-1] + substitution, previous[j] + 5, current[-1] + 5)
            best = min(costs)
            current.append(best)
            moves[i][j] = costs.index(best)
        previous = current
    pairs = []
    while n or m:
        move = moves[n][m] if n and m else (1 if n else 2)
        pairs.append((n-1 if move != 2 else None, m-1 if move != 1 else None))
        n -= move != 2
        m -= move != 1
    return reversed(pairs)


def evaluate(references, payload, tolerance="0", metadata=None):
    tolerance = number(tolerance)
    if tolerance < 0:
        raise ValueError("Допуск суммы должен быть неотрицательным.")
    refs = {}
    for raw in references:
        invoice = Invoice.model_validate(raw)
        if invoice.invoice_number in refs:
            raise ValueError(f"Повторный эталон {invoice.invoice_number}")
        refs[invoice.invoice_number] = invoice
    if not refs:
        raise ValueError("Выберите эталонные счета.")
    preds = predictions(payload)
    if unknown := preds.keys() - refs.keys():
        raise ValueError("Неизвестный счёт: " + ", ".join(sorted(unknown)))
    rows, invoices = [], []
    counts, hits = Counter(), Counter()
    groups = {key: defaultdict(Counter) for key in ("layout", "specialty", "scenario")}
    tp = total_ref = total_pred = exact_docs = 0
    for ident, invoice in refs.items():
        info = (metadata or {}).get(ident, {})
        context = dict(layout=info.get("layout", "—"), specialty=invoice.provider.specialty, scenario=invoice.scenario_id)
        a = [{**{f: normalize(f, getattr(line, f)) for f in FIELDS}, "encounter_id": line.encounter_id}
             for line in invoice.line_items]
        b = preds.get(ident, [])
        tp += sum((Counter(r["code"] for r in a) & Counter(r["code"] for r in b)).values())
        total_ref += len(a)
        total_pred += len(b)
        good = ident in preds
        for i, j in align(a, b, tolerance):
            errors = differences(a[i], b[j], tolerance) if i is not None and j is not None else list(FIELDS)
            status = "extra" if i is None else "missing" if j is None else "incorrect" if errors else "correct"
            good &= status == "correct"
            counts[status] += 1
            for field in FIELDS:
                hits[field] += field not in errors
            for key, value in context.items():
                groups[key][value][status] += 1
            rows.append(dict(invoice_number=ident, **context, status=status, errors=errors,
                             ref_index=None if i is None else i+1, pred_index=None if j is None else j+1,
                             reference=None if i is None else a[i], prediction=None if j is None else b[j]))
        exact_docs += good
        invoices.append(dict(invoice_number=ident, exact=good, submitted=ident in preds, **context,
                             materials=[m.model_dump(mode="json") for m in invoice.materials]))
    def ratio(x, y):
        return x/y if y else None
    return dict(parameters={"amount_tolerance_eur": str(tolerance), "alignment": "ordered-dp-v1"},
                invoices=invoices, rows=rows, invoice_count=len(refs), reference_lines=total_ref, predicted_lines=total_pred,
                counts={s: counts[s] for s in ("correct","incorrect","missing","extra")},
                code_precision=ratio(tp,total_pred), code_recall=ratio(tp,total_ref), code_f1=ratio(2*tp,total_ref+total_pred),
                field_accuracy={f: ratio(hits[f], len(rows)) for f in FIELDS},
                field_errors={f: len(rows)-hits[f] for f in FIELDS}, exact_lines=ratio(counts["correct"],len(rows)),
                exact_invoices=ratio(exact_docs,len(refs)), breakdown=groups)


if __name__ == "__main__":
    import argparse
    from pathlib import Path

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", type=Path, nargs="+", required=True)
    parser.add_argument("--prediction", type=Path, required=True)
    parser.add_argument("--amount-tolerance", default="0")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        report = evaluate([decode(p.read_bytes()) for p in args.reference],
                          decode(args.prediction.read_bytes()), args.amount_tolerance)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    except (OSError, ValueError) as exc:
        parser.exit(2, f"{exc}\n")
