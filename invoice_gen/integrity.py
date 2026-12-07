"""Compare an exported invoice archive to the original validation report."""

import hashlib
import re
from collections import Counter
from zipfile import ZipFile


def verify_invoice_zip(stream, report: dict) -> list[dict]:
    if not isinstance(report, dict) or not isinstance(report.get("invoices"), list):
        raise ValueError("Choose the validation report downloaded with the invoices")
    expected = {}
    for invoice in report["invoices"]:
        if not isinstance(invoice, dict) or not isinstance(invoice.get("files"), dict):
            raise ValueError("Invalid invoice file list in report")
        hashes = invoice.get("sha256")
        if not isinstance(hashes, dict):
            raise ValueError("This report has no file fingerprints. Generate a new batch to verify its files.")
        for kind, filename in invoice["files"].items():
            digest = hashes.get(kind)
            if (kind not in {"pdf", "json"} or not isinstance(filename, str)
                    or not filename.endswith("." + kind) or filename in expected
                    or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)):
                raise ValueError("Invalid or duplicate file entry in the validation report")
            expected[filename] = digest
    if not expected:
        raise ValueError("The report contains no invoice files")
    with ZipFile(stream) as archive:
        members = archive.infolist()
        max_entries = 20_000 if report.get("dataset_version") == "training-pools-v1" else 1000
        if len(members) > max_entries or sum(i.file_size for i in members) > 128 * 1024 * 1024:
            raise ValueError("This archive exceeds the invoice verifier's size limit")
        counts = Counter(i.filename for i in members)
        results = []
        for name in sorted(expected.keys() | counts.keys()):
            if counts[name] > 1:
                status = "Duplicate filename"
            elif name not in expected:
                status = "Unexpected file"
            elif name not in counts:
                status = "Missing file"
            else:
                with archive.open(name) as member:
                    checksum = hashlib.sha256()
                    for block in iter(lambda: member.read(65536), b""):
                        checksum.update(block)
                    digest = checksum.hexdigest()
                status = "Matches report" if digest == expected[name] else "Changed file"
            results.append({"File": name, "Status": status})
    return results
