"""Versioned, declarative document recipes. No executable expressions."""
import hashlib
from datetime import date
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Label = Annotated[str, Field(min_length=1, max_length=48, pattern=r"^[\p{L}][\p{L}0-9 _()./-]*$")]
Value = Annotated[str, Field(min_length=1, max_length=65, pattern=r"^[\p{L}0-9][\p{L}0-9 .&%()_/-]*$")]
Origin = Literal["Vorgabe", "KI-Vorschlag", "Annahme"]
Kind = Literal["Kennung","Datum","Betrag","Ganzzahl","Auswahl","Name","Anschrift","Fällig am","Anteil","Summe","Produkt"]
DERIVED = {"Fällig am","Anteil","Summe","Produkt"}
RESERVED = {"id","version","layout","synthetic","items","totals","locations","spec_id"}


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Column(Model):
    label: Label
    kind: Kind
    low: int = Field(default=1, ge=0, le=1000000)
    high: int = Field(default=100, ge=0, le=1000000)
    choices: list[Value] = Field(default_factory=list,max_length=32)
    chance: int = Field(default=100,ge=1,le=100)
    source: str = ""
    second: str = ""
    condition: str = ""
    equals: str = ""
    origin: Origin = "Annahme"


class UseCaseSpec(Model):
    version: Literal[1] = 1
    name: Label
    document_type: Literal["Rechnung","Tabelle","Dokument"]
    fields: list[Column] = Field(min_length=1,max_length=36)
    layouts: list[Literal["Klassisch","Kompakt"]] = Field(default_factory=list,max_length=2)
    formats: list[Literal["PDF","JSON","CSV"]] = Field(min_length=1,max_length=3)
    labor: list[Value] = Field(default_factory=list,max_length=24)
    parts: list[Value] = Field(default_factory=list,max_length=24)
    max_items: int = Field(default=6,ge=1,le=80)
    tax_percent: int = Field(default=0, ge=0, le=100)
    origin: Origin = "Annahme"
    confirmed: bool = False

    @property
    def id(self):
        return hashlib.sha256(self.model_dump_json().encode()).hexdigest()[:20]

    @model_validator(mode="after")
    def consistent(self):
        if "JSON" not in self.formats or ("PDF" in self.formats)!=bool(self.layouts):
            raise ValueError("JSON ist erforderlich. Für PDF bitte mindestens ein Layout wählen.")
        if len(set(self.layouts))!=len(self.layouts) or len(set(self.formats))!=len(self.formats):
            raise ValueError("Jedes Layout und Format nur einmal wählen.")
        if self.document_type=="Rechnung":
            if not self.labor or self.max_items < 1+bool(self.parts):
                raise ValueError("Leistungsarten und genügend Positionen für jede Gruppe angeben.")
        elif self.labor or self.parts or self.tax_percent:
            raise ValueError("Positionen und Steuersatz sind nur für Rechnungen verfügbar.")
        known={}
        for f in self.fields:
            if f.label.casefold() in RESERVED or f.label.casefold() in {k.casefold() for k in known}:
                raise ValueError(f"{f.label} ist reserviert oder doppelt.")
            if f.low>f.high or f.kind=="Anteil" and f.high>100 or f.kind=="Fällig am" and f.high>3650:
                raise ValueError(f"{f.label} hat ungültige Grenzen.")
            if f.kind=="Auswahl" and not f.choices:
                raise ValueError(f"{f.label} benötigt Auswahlwerte.")
            if f.kind!="Auswahl" and f.choices:
                raise ValueError(f"{f.label} unterstützt keine Auswahlliste.")
            if bool(f.condition)!=bool(f.equals) or (f.condition and
                    (f.condition not in known or f.equals not in known[f.condition].choices)):
                raise ValueError(f"{f.label} benötigt ein vorheriges Auswahlfeld mit passendem Wert.")
            if bool(f.source)!=(f.kind in DERIVED) or bool(f.second)!=(f.kind in ("Summe","Produkt")):
                raise ValueError(f"{f.label} hat fehlende oder überzählige Bezugsfelder.")
            for key in filter(None,[f.source,f.second]):
                ref=known.get(key)
                allowed={"Datum"} if f.kind=="Fällig am" else {"Betrag","Ganzzahl","Anteil"}
                if not ref or ref.kind not in allowed or ref.chance<100 or ref.condition:
                    raise ValueError(f"{f.label} benötigt ein passendes vorheriges Pflichtfeld.")
            known[f.label]=f
        return self


class Plan(Model):
    spec: UseCaseSpec
    count: int = Field(ge=1, le=10000)
    seed: int = Field(ge=0, le=2147483647)
    start: date
    end: date

    @model_validator(mode="after")
    def check(self):
        if not self.spec.confirmed or not date(1900,1,1)<=self.start<=self.end<=date(9900,1,1):
            raise ValueError("Bitte Regeln bestätigen und Zeitraum prüfen.")
        return self


def save(root: Path, spec: UseCaseSpec):
    spec=UseCaseSpec.model_validate_json(spec.model_dump_json())
    if not spec.confirmed:
        raise ValueError("Bitte zuerst die Regeln bestätigen.")
    folder=root/"specs"
    folder.mkdir(parents=True,exist_ok=True)
    path=folder/(spec.id+".json")
    if not path.exists():
        from tempfile import NamedTemporaryFile
        with NamedTemporaryFile(dir=folder,delete=False) as handle:
            handle.write(spec.model_dump_json(indent=2).encode())
        Path(handle.name).replace(path)
    return path


def saved(root):
    for path in sorted((root/"specs").glob("*.json"), key=lambda f:f.stat().st_mtime,reverse=True):
        try:
            spec=UseCaseSpec.model_validate_json(path.read_bytes())
            if spec.confirmed and path.stem==spec.id:
                yield spec
        except (ValueError,OSError):
            continue


def car():
    return UseCaseSpec(name="Kfz-Rechnung",document_type="Rechnung",formats=["PDF","JSON"],
        layouts=["Klassisch","Kompakt"],tax_percent=19, labor=["Inspektion","Bremsenservice","Montage","Diagnose"],
        parts=["Ölfilter","Dichtung","Bremsscheibe","Zündkerze"],fields=[
        Column(label="Kundennummer",kind="Kennung"), Column(label="Kunde",kind="Name"),
        Column(label="Anschrift",kind="Anschrift"), Column(label="Werkstatt",kind="Auswahl",
            choices=["Musterwerkstatt Nord GmbH","Testgarage Süd GmbH"]),
        Column(label="Werkstattanschrift",kind="Anschrift"),
        Column(label="Fahrzeug",kind="Auswahl",choices=["Kombi","Kleinwagen","Transporter"]),
        Column(label="Baujahr",kind="Ganzzahl",low=2005,high=2024),
        Column(label="Kilometerstand",kind="Ganzzahl",high=250000),
        Column(label="Rechnungsdatum",kind="Datum"),
        Column(label="Zahlungsziel",kind="Fällig am",source="Rechnungsdatum",low=7,high=30)])


def claims():
    return UseCaseSpec(name="Versicherungsschäden",document_type="Tabelle",formats=["CSV","JSON"],fields=[
        Column(label="Schadennummer",kind="Kennung"),Column(label="Police",kind="Kennung"),
        Column(label="Kundennummer",kind="Kennung"),Column(label="Schadentag",kind="Datum"),
        Column(label="Kategorie",kind="Auswahl",choices=["Wasser","Glas","Diebstahl","Sturm"]),
        Column(label="Forderung",kind="Betrag",low=50,high=20000),
        Column(label="Status",kind="Auswahl",choices=["Reguliert","Abgelehnt","Offen"]),
        Column(label="Bewilligt",kind="Anteil",source="Forderung",low=10,high=100,
               condition="Status",equals="Reguliert")])


def rental():
    return UseCaseSpec(name="Mietrechnung",document_type="Rechnung",formats=["PDF","JSON"],
        layouts=["Klassisch","Kompakt"],labor=["Monatsmiete"],max_items=1,fields=[
        Column(label="Mieter",kind="Name"),Column(label="Mietobjekt",kind="Anschrift"),
        Column(label="Periodenbeginn",kind="Datum"),
        Column(label="Periodenende",kind="Fällig am",source="Periodenbeginn",low=27,high=30)])


def blank():
    return UseCaseSpec(name="Eigener Beleg",document_type="Dokument",formats=["JSON","PDF"],
        layouts=["Klassisch"],fields=[Column(label="Vorgang",kind="Kennung"),Column(label="Datum",kind="Datum")])
