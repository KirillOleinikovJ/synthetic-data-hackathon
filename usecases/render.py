"""Text PDF with measured text positions in PDF points, independent of screen DPI."""
from datetime import datetime, timezone
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from fpdf import FPDF
from pypdf import PdfReader


def eur(value):
    return f"{Decimal(value):,.2f}".translate(str.maketrans(",.",".,"))+" EUR"


def render(spec,row):
    pdf=FPDF()
    pdf.set_creation_date(datetime(2024,1,1,tzinfo=timezone.utc))
    pdf.set_auto_page_break(False)
    pdf.core_fonts_encoding="cp1252"
    family="Helvetica"
    try:
        (spec.model_dump_json()+str(row)).encode("cp1252")
    except UnicodeEncodeError:
        path=next((p for p in (Path("C:/Windows/Fonts/arial.ttf"),Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")) if p.exists()),None)
        if path is None:
            raise ValueError("Bitte eine Schriftart mit den benötigten Zeichen installieren.")
        family="Unicode"
        pdf.add_font(family,fname=str(path))
    compact=row["layout"]=="Kompakt"
    expected=[]
    positions={}
    def write(key,x,y,value,width,size=10,bold=False):
        text=str(value)
        while True:
            pdf.set_font(family,"B" if bold and family=="Helvetica" else "",size)
            length=pdf.get_string_width(text)
            if length<=width:
                break
            size-=0.5
            if size<6:
                raise ValueError("Die Beschriftung ist zu lang für das PDF. Bitte kürzen.")
        pdf.text(x,y,text)
        expected.append(text)
        if key:
            positions[key]=dict(page=pdf.page_no(),x=round(x*pdf.k,2),y=round((pdf.h-y)*pdf.k,2),
                                width=round(length*pdf.k,2),font_pt=size)
    def page():
        pdf.add_page()
        pdf.set_fill_color(*( (12,112,105) if compact else (22,52,81) ))
        pdf.rect(0,0,210,29,"F")
        pdf.set_text_color(255,255,255)
        write("",15,13,spec.name,130,16,True)
        write("id",151,13,row["id"],45,11)
        write("",15,22,"SYNTHETISCH  /  TESTDATEN",120,9)
        write("",151,22,f"Seite {pdf.page_no()}",45,9)
        pdf.set_text_color(24,48,68)
        return 40
    y=page()
    fields=[f for f in spec.fields if f.label in row]
    for j,f in enumerate(fields):
        if y>271:
            y=page()
        value=row[f.label]
        if f.kind in ("Betrag","Summe","Anteil","Produkt"):
            value=eur(value)
        if f.kind in ("Datum","Fällig am"):
            value=".".join(value.split("-")[::-1])
        if compact:
            x=15+92*(j%2)
            write("",x,y,f.label,87,8,True)
            write(f.label,x,y+5,value,87)
            if j%2 or j==len(fields)-1:
                y+=13
        else:
            write("",15,y,f.label,68,9,True)
            write(f.label,85,y,value,110)
            y+=8
    if "items" in row:
        y+=5
        for j,item in enumerate(row["items"]):
            if y>262 or j==0:
                if y>262:
                    y=page()
                pdf.set_fill_color(231,241,245)
                pdf.rect(14,y-5,182,8,"F")
                for x,val in zip([15,46,116,132,165],["Art","Bezeichnung","Anz.","Einzelpreis","Betrag"]):
                    write("",x,y,val,28,9,True)
                y+=9
            for key,x,width in zip(("category","description","quantity","unit","amount"),(15,46,116,132,165),(30,68,14,32,31)):
                value=eur(item[key]) if key in ("unit","amount") else item[key]
                write(f"items.{j}.{key}",x,y,value,width,9)
            y+=7 if compact else 9
        if y>249:
            y=page()
        y+=6
        for key,label in [("net","Netto"),("vat",f"Umsatzsteuer ({spec.tax_percent} %)"),("gross","Gesamtbetrag")]:
            write("",103,y,label,52,10,True)
            write("totals."+key,156,y,eur(row["totals"][key]),40,10,True)
            y+=8
    blob=bytes(pdf.output())
    reader=PdfReader(BytesIO(blob))
    actual="".join(p.extract_text() for p in reader.pages)
    if "".join(actual.split())!="".join("".join(expected).split()):
        raise ValueError("Die PDF-Texte stimmen nicht mit den erwarteten Feldwerten überein.")
    return blob,dict(system="PDF points, bottom left, text baseline",fields=positions)
