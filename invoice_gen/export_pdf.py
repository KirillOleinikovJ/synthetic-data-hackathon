from __future__ import annotations

from datetime import datetime, time, timezone
from decimal import Decimal
from pathlib import Path

from fpdf import FPDF

from invoice_gen.models import Invoice
from invoice_gen.names import greeting_line, split_person

# Helvetica core fonts are Latin-1; fold common German chars for reliable PDF output.
_TRANSLATE = str.maketrans(
    {
        "Ä": "Ae",
        "Ö": "Oe",
        "Ü": "Ue",
        "ä": "ae",
        "ö": "oe",
        "ü": "ue",
        "ß": "ss",
        "–": "-",
        "—": "-",
        "€": "EUR",
    }
)

TRAINING_LAYOUTS = ("letter", "practice", "statement")
ALL_LAYOUTS = TRAINING_LAYOUTS + ("compact","ledger","timeline")


def _t(text: str) -> str:
    return str(text).translate(_TRANSLATE).encode("latin-1", "replace").decode("latin-1")


def _eur(value) -> str:
    return f"{value:.2f}".replace(".", ",") + " EUR"


def _d(value) -> str:
    return value.strftime("%d.%m.%Y")


def _patient_greeting(invoice: Invoice) -> str:
    last_name = invoice.patient.last_name or split_person(invoice.patient.full_name).last_name
    return greeting_line(invoice.patient.salutation, last_name)


def _fit_lines(pdf: FPDF, width: float, text: str, line_h: float) -> list[str]:
    value = _t(text)
    parts = value.split("\n")
    if all(pdf.get_string_width(p) <= width-2*pdf.c_margin for p in parts):
        return parts
    lines = pdf.multi_cell(width, line_h, value, align="L", dry_run=True, output="LINES")
    return lines or [""]


def _paint_row(
    pdf: FPDF,
    widths: tuple[float, ...],
    texts: list[str],
    line_h: float,
    font_size: float,
    *,
    style: str = "",
    on_break=None,
) -> None:
    pdf.set_font("Helvetica", style, font_size)
    wrapped = [_fit_lines(pdf, width - 1, text, line_h) for width, text in zip(widths, texts)]
    height = max(len(lines) for lines in wrapped) * line_h + 1
    if pdf.get_y() + height > pdf.page_break_trigger:
        pdf.add_page()
        if on_break is not None:
            on_break()
            pdf.set_font("Helvetica", style, font_size)
    x0 = pdf.l_margin
    y0 = pdf.get_y()
    x = x0
    for width, lines in zip(widths, wrapped):
        if x+width > pdf.w-pdf.r_margin+0.1 or y0+height>pdf.page_break_trigger+0.1:
            raise ValueError("Die Tabelle überschreitet den Satzspiegel.")
        if any(pdf.get_string_width(line)>width-1 for line in lines):
            raise ValueError("Die Tabellenzeile ist zu breit.")
        if pdf.layout in ("compact","timeline"):
            pdf.line(x,y0+height,x+width,y0+height)
        else:
            pdf.rect(x, y0, width, height)
        pdf.set_xy(x + 0.4, y0 + 0.3)
        for i,line in enumerate(lines):
            pdf.set_xy(x+0.4,y0+0.3+i*line_h)
            pdf.cell(width-1,line_h,line,align="L")
        x += width
    pdf.set_xy(x0, y0 + height)


class InvoicePDF(FPDF):
    training = False

    def footer(self) -> None:
        self.set_y(-12)
        self.set_font("Helvetica", "I", 8)
        label = "SYNTHETISCHES TRAININGSDOKUMENT" if self.training else "Synthetic Data on Demand"
        self.cell(0, 8, f"Seite {self.page_no()}/{{nb}} | {label}", align="C")


def write_invoice_pdf(
    invoice: Invoice, path: Path | str, *, reproducible: bool = False, layout: str | None = None,
) -> Path:
    """Render a German-style GOÄ invoice PDF from the same Invoice model as JSON."""
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(render_pdf(invoice, reproducible=reproducible, layout=layout))
    return out


def render_pdf(invoice, *, reproducible=False, layout=None):

    if layout is not None and layout not in ALL_LAYOUTS:
        raise ValueError(f"Unknown training layout: {layout}")
    pdf = InvoicePDF(format="A4")
    pdf.layout = layout
    pdf.training = layout is not None
    if reproducible:
        pdf.set_creation_date(datetime.combine(invoice.issue_date, time.min, tzinfo=timezone.utc))
    pdf.alias_nb_pages()
    pdf.set_auto_page_break(auto=True, margin=18)
    pdf.add_page()

    pr = invoice.provider
    pa = invoice.patient

    if layout in ALL_LAYOUTS[1:]:
        _training_heading(pdf, invoice, layout)
    else:
        pdf.set_font("Helvetica", "B", 12)
        pdf.cell(0, 6, _t(pr.physician_name), new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", "", 10)
        pdf.cell(0, 5, _t(pr.specialty), new_x="LMARGIN", new_y="NEXT")
        pdf.cell(0, 5, _t(f"{pr.address.street}, {pr.address.postal_code} {pr.address.city}"),
                 new_x="LMARGIN", new_y="NEXT")
        pdf.ln(4)
        pdf.multi_cell(100, 5, _t(f"{pa.salutation} {pa.full_name}\n{pa.address.street}\n"
                                   f"{pa.address.postal_code} {pa.address.city}"))
        meta_y = pdf.get_y() - 15
        pdf.set_xy(120, meta_y)
        pdf.multi_cell(80, 5, _t(f"Rechnungsdatum: {_d(invoice.issue_date)}\n"
                                 f"Rechnungs-Nr.: {invoice.invoice_number}\n"
                                 f"Patientennummer: {invoice.patient_number}"))
        pdf.set_y(max(pdf.get_y(), meta_y + 20))
        pdf.ln(4)

    pdf.set_font("Helvetica", "", 10)
    if layout in ALL_LAYOUTS[1:]:
        pdf.multi_cell(0, 5, _t(f"Leistungszeitraum: {_d(invoice.service_period_start)} – "
                                 f"{_d(invoice.service_until)}\nAnlass: {invoice.diagnosis}\n"
                                 f"Abrechnung: {invoice.billing_rule}"), new_x="LMARGIN", new_y="NEXT")
    else:
        pdf.multi_cell(
            0,
            5,
            _t(
                f"{_patient_greeting(invoice)}\n\n"
                f"fuer aerztliche Bemuehungen bis {_d(invoice.service_until)} "
                f"erlaube ich mir zu berechnen: {_eur(invoice.totals.gross_eur)}.\n\n"
                f"Behandlung von {pa.salutation} {pa.full_name}, geb. {_d(pa.birth_date)}.\n"
                f"Diagnose(n): {invoice.diagnosis}\n"
                f"Berechnet nach der {invoice.billing_rule}."
            ),
        )
    pdf.ln(3)

    cols = (26, 14, 82, 14, 22, 32)
    headers = ("Datum / Sitzung", "Nr.", "Leistungsbezeichnung", "Anz.", "Faktor", "Betrag")
    order = (0, 1, 2, 3, 4, 5)
    line_height = 4
    if layout == "practice":
        cols = (16, 77, 28, 16, 24, 29)
        headers = ("GOAE", "Aerztliche Leistung", "Erbracht am", "Menge", "Satz", "EUR")
        order = (1, 2, 0, 3, 4, 5)
    elif layout == "statement":
        cols = (65, 17, 26, 17, 26, 39)
        headers = ("Position / Beschreibung", "Ziffer", "Datum", "Anzahl", "Steigerung", "Einzelbetrag")
        order = (2, 1, 0, 3, 4, 5)
        line_height = 5

    variants={
        "compact":((1,0,2,4,3,5),(16,28,82,20,15,29),3.7),
        "ledger":((0,3,1,4,5,2),(28,15,16,19,28,84),4.5),
        "timeline":((0,2,1,3,5,4),(29,80,16,15,29,21),5),
    }
    if layout in variants:
        order,cols,line_height=variants[layout]
        headers=tuple(("Datum","Ziffer","Leistung","Menge","Faktor","Betrag")[i] for i in order)

    def _header() -> None:
        _paint_row(pdf, cols, list(headers), line_height, 8, style="B")

    _header()
    for row_index, item in enumerate(invoice.line_items):
        if layout == "statement" and row_index == 4:
            pdf.add_page()
            pdf.set_font("Helvetica", "B", 10)
            pdf.cell(0, 7, f"Fortsetzung | {invoice.invoice_number}", new_x="LMARGIN", new_y="NEXT")
            _header()
        if layout=="timeline" and (not row_index or item.service_date!=invoice.line_items[row_index-1].service_date):
            if pdf.get_y()+34>pdf.page_break_trigger:
                pdf.add_page()
                _header()
            pdf.set_font("Helvetica","B",9)
            pdf.cell(0,7,"Termin am "+_d(item.service_date),new_x="LMARGIN",new_y="NEXT")
        quantity = str(int(item.quantity)) if item.quantity == int(item.quantity) else str(item.quantity)
        visit = item.service_date.isoformat() if layout == "practice" else (
            _d(item.service_date) if layout in ("statement",*variants) else item.service_date.strftime("%d.%m.%y")
        )
        if item.encounter_id:
            visit = f"{visit}\n{item.encounter_id}"
        values = (visit, item.code, item.description, quantity, f"{item.factor:.3f}".replace(".", ","),
                  _eur(item.line_total_eur).replace(" EUR", ""))
        _paint_row(pdf, cols, [values[i] for i in order], line_height, 8, on_break=_header)

    reasons = [
        item
        for item in invoice.line_items
        if item.factor_justification and item.factor > Decimal("2.3")
    ]
    if reasons:
        pdf.ln(2)
        pdf.set_x(pdf.l_margin)
        pdf.set_font("Helvetica", "B", 9)
        pdf.multi_cell(0, 5, _t("Begruendung einer Steigerung ueber 2,3 (GOAE Par. 5)"), new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", "", 8)
        for item in reasons:
            pdf.set_x(pdf.l_margin)
            pdf.multi_cell(
                0,
                4,
                _t(
                    f"GOAE {item.code} am {_d(item.service_date)}, Faktor {item.factor}: "
                    f"{item.factor_justification}"
                ),
                new_x="LMARGIN",
                new_y="NEXT",
            )

    pdf.set_font("Helvetica", "B", 9)
    pdf.cell(
        0,
        6,
        _t(f"Summe aerztliche Leistung: {_eur(invoice.totals.services_eur)}"),
        new_x="LMARGIN",
        new_y="NEXT",
    )
    pdf.ln(2)

    if invoice.materials:
        pdf.set_font("Helvetica", "B", 10)
        pdf.cell(0, 6, _t("Sachkosten / Auslagen Par. 10 GOAE"), new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", "B", 9)
        mcols = (120, 20, 40)
        for w, h in zip(mcols, ("Bezeichnung", "Menge", "Betrag")):
            pdf.cell(w, 6, _t(h), border=1)
        pdf.ln()
        pdf.set_font("Helvetica", "", 8)
        for mat in invoice.materials:
            row = (
                mat.description,
                str(int(mat.quantity)),
                _eur(mat.line_total_eur).replace(" EUR", ""),
            )
            for w, value in zip(mcols, row):
                pdf.cell(w, 5, _t(value), border=1)
            pdf.ln()
        pdf.set_font("Helvetica", "B", 9)
        pdf.cell(
            0,
            6,
            _t(f"Summe Sachkosten: {_eur(invoice.totals.materials_eur)}"),
            new_x="LMARGIN",
            new_y="NEXT",
        )

    pdf.ln(2)
    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(
        0,
        7,
        _t(f"Rechnungsbetrag gesamt: {_eur(invoice.totals.gross_eur)}"),
        new_x="LMARGIN",
        new_y="NEXT",
    )
    pdf.ln(2)
    pdf.set_font("Helvetica", "", 10)
    payment_label = (
        f"Zahlungsfrist (Beispieldaten): {_d(invoice.payment_due_date)}\n" if pdf.training else
        f"Bitte ueberweisen Sie den Betrag bis {_d(invoice.payment_due_date)} auf folgendes Konto:\n"
    )
    pdf.multi_cell(
        0,
        5,
        _t(
            f"{payment_label}"
            f"Bank: {invoice.bank.bank_name}\n"
            f"IBAN: {invoice.bank.iban}\n"
            f"BIC: {invoice.bank.bic}\n\n"
            f"Mit freundlichen Gruessen\n{pr.physician_name}"
        ),
    )
    if invoice.notes:
        pdf.ln(3)
        pdf.set_font("Helvetica", "I", 8)
        pdf.multi_cell(0, 4, _t(invoice.notes))

    return bytes(pdf.output())


def _training_heading(pdf: FPDF, invoice: Invoice, layout: str) -> None:
    provider, patient = invoice.provider, invoice.patient
    if layout in ("compact","timeline","ledger"):
        titles={"compact":"Kurzrechnung","timeline":"Behandlungsverlauf","ledger":"Honoraraufstellung"}
        pdf.set_font("Times" if layout=="ledger" else "Helvetica","B",16)
        pdf.cell(0,10,titles[layout]+"   /   "+invoice.invoice_number,align="C" if layout=="ledger" else "L",new_x="LMARGIN",new_y="NEXT")
        pdf.set_font("Helvetica","",9)
        blocks=[f"Praxis {provider.physician_name} | {provider.specialty}\n{provider.address.street}, {provider.address.postal_code} {provider.address.city}",
                f"{patient.full_name}, geb. {_d(patient.birth_date)} | {invoice.patient_number}\n{patient.address.street}, {patient.address.postal_code} {patient.address.city}"]
        if layout=="compact":
            y=pdf.get_y()
            pdf.multi_cell(93,5,_t(blocks[0]))
            end=pdf.get_y()
            pdf.set_xy(106,y)
            pdf.multi_cell(93,5,_t(blocks[1]))
            pdf.set_y(max(end,pdf.get_y()))
        else:
            for block in (blocks if layout=="ledger" else reversed(blocks)):
                pdf.multi_cell(0,5,_t(block),align="C" if layout=="ledger" else "L",new_x="LMARGIN",new_y="NEXT")
        pdf.cell(0,7,"Ausgestellt am "+_d(invoice.issue_date),align="R",new_x="LMARGIN",new_y="NEXT")
        return
    practice = layout == "practice"
    pdf.set_font("Helvetica" if practice else "Times", "B", 18)
    pdf.cell(0, 11, "PRAXISRECHNUNG" if practice else "Aerztliche Liquidation",
             align="R" if practice else "L", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 10)
    blocks = [
        f"Beleg {invoice.invoice_number} | Ausgestellt am {_d(invoice.issue_date)}",
        f"Praxis: {provider.physician_name} | {provider.specialty}\n"
        f"{provider.address.street}, {provider.address.postal_code} {provider.address.city}",
        f"Patient: {patient.full_name}, geb. {_d(patient.birth_date)} | Patienten-ID {invoice.patient_number}\n"
        f"{patient.address.street}, {patient.address.postal_code} {patient.address.city}",
    ]
    for block in (blocks if practice else (blocks[2], blocks[1], blocks[0])):
        pdf.multi_cell(0, 5, _t(block), align="R" if practice else "L", new_x="LMARGIN", new_y="NEXT")
        pdf.ln(2)
