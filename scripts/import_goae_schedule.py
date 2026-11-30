"""Build the read-only GOÄ reference from the official XML ZIP."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
from pathlib import Path
from urllib.request import urlopen
from xml.etree import ElementTree
from zipfile import ZipFile

SOURCE = "https://www.gesetze-im-internet.de/go__1982/xml.zip"
DESTINATION = Path(__file__).resolve().parents[1] / "data" / "goae_schedule.json"
CODE = re.compile(r"([0-9]{1,4}[a-z]?|[A-Z](?: [0-9])?)(?:\.(H[1-4]?))?")
SECTION = re.compile(r"[A-P]\.")
CODE_RANGE = re.compile(r"(\d+) bis (\d+)")


def cell_text(cell: ElementTree.Element) -> str:
    return " ".join("".join(cell.itertext()).split())


def import_schedule(archive: bytes) -> dict:
    with ZipFile(io.BytesIO(archive)) as source:
        root = ElementTree.fromstring(source.read("BJNR015220982.xml"))
    if root.get("doknr") != "BJNR015220982":
        raise ValueError("Expected the official GOÄ document BJNR015220982")

    annex, = [
        norm.find("textdaten/text/Content")
        for norm in root.findall("norm") if norm.findtext("metadaten/enbez") == "Anlage"
    ]
    contents, *tables = annex.iter("table")
    sections = {}
    ranges = []
    for row in contents.iter("row"):
        cells = [cell_text(cell) for cell in row]
        if len(cells) == 4 and SECTION.fullmatch(cells[1]):
            section = cells[1][0]
            sections[section] = cells[2]
            bounds = CODE_RANGE.fullmatch(cells[0])
            if bounds:
                ranges.append((section, int(bounds[1]), int(bounds[2])))
    if set(sections) != set("ABCDEFGHIJKLMNOP") or len(ranges) != 15:
        raise ValueError("The GOÄ section overview has changed")

    services = {}
    for table in tables:
        previous_code = None
        for row in table.iter("row"):
            cells = [cell_text(cell) for cell in row]
            if len(cells) < 4:
                continue
            code_cell, description, points, _ = cells[-4:]
            match = CODE.fullmatch(code_cell)
            if not match:
                # The XML splits the text and points of K 1 across two rows.
                if previous_code == "K 1" and not code_cell and points.isdecimal() and description:
                    entry = services[previous_code]
                    if entry["points"] is None:
                        entry["description"] += " " + description
                        entry["points"] = int(points)
                continue
            code, marker = match.groups()
            if code in services or not description:
                raise ValueError(f"Duplicate or incomplete GOÄ position {code}")
            if code[0].isdigit():
                number = int(re.match(r"[0-9]+", code)[0])
                section, = [key for key, first, last in ranges if first <= number <= last]
            else:
                section = "B"
            services[code] = {
                "code": code,
                "section": section,
                "description": description,
                "points": int(points) if points.isdecimal() else None,
            }
            if marker:
                services[code]["marker"] = marker
            previous_code = code

    if {entry["section"] for entry in services.values()} != set(sections) - {"A"}:
        raise ValueError("Expected positions in every numbered GOÄ section B–P")
    return {
        "source": {
            "document": root.get("doknr"),
            "xml_build": root.get("builddate"),
            "url": SOURCE,
            "sha256": hashlib.sha256(archive).hexdigest(),
        },
        "sections": sections,
        "services": list(services.values()),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--xml-zip", type=Path, help="Local official source ZIP")
    parser.add_argument("--out", type=Path, default=DESTINATION)
    args = parser.parse_args()
    if args.xml_zip:
        archive = args.xml_zip.read_bytes()
    else:
        with urlopen(SOURCE, timeout=30) as response:
            archive = response.read()
    result = import_schedule(archive)
    args.out.write_text(json.dumps(result, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"Imported {len(result['services'])} GOÄ positions to {args.out}")


if __name__ == "__main__":
    main()
