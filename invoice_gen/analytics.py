"""Descriptive measurements. No scalar quality score or clinical inference."""

from collections import Counter, defaultdict
from datetime import date
from hashlib import sha256
from math import log, sqrt
from statistics import median, pstdev, mean, quantiles
from random import Random
import json
from pathlib import Path
from zipfile import ZipFile


def stats(values):
    seq = list(values)
    observed = [x for x in seq if x is not None and x != ""]
    n = len(observed)
    freq = Counter(observed)
    k = len(freq)
    mode, count = freq.most_common(1)[0] if n else (None, 0)
    entropy = -sum((v / n) * log(v / n) for v in freq.values()) / log(k) if k > 1 else (0 if n else None)
    result = dict(
        n=n,
        distinct=k,
        mode=mode,
        share=count / n if n else None,
        missing=1 - n / len(seq) if seq else None,
        constant=k == 1,
        rare=sum(v <= 2 for v in freq.values()),
        evenness=entropy,
        top5=sum(v for _, v in freq.most_common(5)) / n if n else None,
    )
    if n and all(type(x) in (float, int) for x in observed):
        q = quantiles(observed, n=4, method="inclusive") if n > 1 else [mode] * 3
        result.update(
            min=min(observed),
            q25=q[0],
            median=median(observed),
            q75=q[2],
            max=max(observed),
            sd=pstdev(observed),
            mean=mean(observed),
        )
    return result


def association(left, right):
    """Bias-corrected Cramér's V, suppress small or sparse tables."""
    pairs = Counter((a, b) for a, b in zip(left, right, strict=True) if a is not None and b is not None)
    a, b = Counter(), Counter()
    for (x, y), c in pairs.items():
        a[x] += c
        b[y] += c
    n = sum(a.values())
    r, k = len(a), len(b)
    if n < 30 or min(r, k) < 2 or r * k > n or min(a.values()) * min(b.values()) / n < 1:
        return None
    expected = [(x, y, u * v / n) for x, u in a.items() for y, v in b.items()]
    if sum(e < 5 for _, _, e in expected) > 0.2 * r * k:
        return None
    chi = sum((pairs[x, y] - e) ** 2 / e for x, y, e in expected)
    phi = max(0, chi / n - (r - 1) * (k - 1) / (n - 1))
    denom = min(r - 1 - (r - 1) ** 2 / (n - 1), k - 1 - (k - 1) ** 2 / (n - 1))
    return sqrt(phi / denom) if denom > 0 else None


def records(source):
    archive = ZipFile(source) if source.is_file() else None
    try:

        def read(name):
            return archive.read(name) if archive else (source / name).read_bytes()

        manifest = read("manifest.jsonl")
        for line in manifest.splitlines():
            row = json.loads(line)
            name = row["files"]["json"]
            if Path(name).name != name or name != row["invoice_number"] + ".json":
                raise ValueError("Ungültiger Dateiname.")
            blob = read("pairs/" + name)
            if sha256(blob).hexdigest() != row["sha256"]["json"]:
                raise ValueError("Referenz verändert. Datensatz erneut prüfen.")
            yield row, json.loads(blob)
    finally:
        if archive:
            archive.close()


def coverage(allowed, used):
    if not allowed:
        return None
    codes = set(allowed)
    return dict(
        eligible=sorted(codes),
        used=sorted(codes & set(used)),
        missing=sorted(codes - set(used)),
        extra=sorted(set(used) - codes),
        rare=sorted(k for k in codes if 0 < used.get(k, 0) <= 2),
        share=len(codes & set(used)) / len(codes),
    )


def analyse(source, report):
    fields = defaultdict(list)
    columns = defaultdict(list)
    duplicate = Counter()
    profiles = Counter()
    extras = Counter()
    size = report["count"]
    for i, (r, d) in enumerate(records(source)):
        lines = d["line_items"]
        area = d["provider"]["specialty"]
        layout = r["layout"]
        dates = sorted({l["service_date"] for l in lines})
        codes = [l["code"] for l in lines]
        first = date.fromisoformat(dates[0])
        dob = date.fromisoformat(d["patient"]["birth_date"])
        age = first.year - dob.year - int((first.month, first.day) < (dob.month, dob.day))
        profile = d["scenario_id"]
        profiles[profile] += 1
        visits = defaultdict(list)
        for l in lines:
            visits[l["service_date"], l["encounter_id"]].append(l["code"])
            for key, x in [
                ("Menge", float(l["quantity"])),
                ("Faktor", float(l["factor"])),
                ("GOÄ", l["code"]),
                ("Zeilenbetrag", float(l["line_total_eur"])),
                ("Leistungstag", l["service_date"]),
            ]:
                fields[key].append(x)
        shape = area + " " + " / ".join("+".join(v) for v in visits.values())
        gross = float(d["totals"]["gross_eur"])
        for key, x in [
            ("Fachrichtung", area),
            ("Layout", layout),
            ("Rechnungsdatum", d["issue_date"]),
            ("Zahlungsziel", d["payment_due_date"]),
            ("Alter", age),
            ("Anlass", d.get("diagnosis")),
            ("Positionen", len(lines)),
            ("Besuche", len(visits)),
            ("Fallprofil", profile),
            ("Ablauf", shape),
            ("Gesamtbetrag", gross),
        ]:
            fields[key].append(x)
        extras["Wochenendtermine"] += any(date.fromisoformat(x).weekday() > 4 for x in dates)
        extras["Mehrere Behandlungstage"] += len(dates) > 1
        main = [c for c in codes if c != "1"]
        extras["Wiederholte Untersuchung"] += len(main) > len(set(main))
        extras["Wiederholte Ziffer"] += len(codes) > len(set(codes))
        extras["Material"] += bool(d["materials"])
        extras["Begründung"] += any(l.get("factor_justification") for l in lines)
        extras["Beschreibung über 120 Zeichen"] += any(len(l["description"]) > 120 for l in lines)
        extras["Mindestens vier Positionen"] += len(lines) >= 4
        duplicate[
            (
                shape,
                d.get("diagnosis"),
                tuple((l["quantity"], l["factor"], l["line_total_eur"]) for l in lines),
                json.dumps(d["materials"], sort_keys=True),
                layout,
            )
        ] += 1
        for key, x in [
            ("Fachrichtung", area),
            ("Layout", layout),
            ("Anlass", d.get("diagnosis")),
            ("Besuche", len(visits)),
            ("Material", bool(d["materials"])),
            ("Komplex", len(lines) >= 4),
            ("Betragsklasse", int(gross // 50)),
            ("Höchstfaktor", max(float(l["factor"]) for l in lines)),
            ("Wochentag", first.weekday()),
            ("Nummernblock", i * 4 // size),
            ("Patientenkennung", d["patient_number"]),
            ("Rechnungskennung", d["invoice_number"]),
            ("Fallprofil", profile),
        ]:
            columns[key].append(x)
    n = len(fields["Layout"])
    if n != size:
        raise ValueError("Manifest und Dokumentanzahl widersprechen sich.")
    metrics = {k: stats(v) for k, v in fields.items()}
    codes = Counter(fields["GOÄ"])
    eligible = report.get("eligible") or {}
    for key in ("Patientenkennung", "Rechnungskennung"):
        # Quartiles of sorted identifiers reveal ordering artefacts without retaining identities.
        ranks = {v: i * 4 // n for i, v in enumerate(sorted(columns[key]))}
        columns[key] = [ranks[v] for v in columns[key]]
    corr = {}
    for left, others in [
        ("Fachrichtung", ["Layout", "Besuche", "Komplex", "Betragsklasse", "Material"]),
        ("Layout", ["Anlass", "Höchstfaktor", "Wochentag"]),
        ("Nummernblock", ["Fachrichtung", "Fallprofil"]),
        ("Patientenkennung", ["Fachrichtung", "Layout", "Fallprofil"]),
        ("Rechnungskennung", ["Fachrichtung", "Layout", "Fallprofil"]),
    ]:
        for right in others:
            corr[left + " × " + right] = association(columns[left], columns[right])
    settings = report.get("sampling") or {}
    if not isinstance(settings, dict):
        settings = {}
    findings = []

    def note(field, observation, impact, action, level="Warnung"):
        findings.append(
            dict(Stufe=level, Feld=field, Beobachtung=observation, Bedeutung=impact, Empfehlung=action)
        )

    for k in ["Rechnungsdatum", "Zahlungsziel", "Anlass", "Menge", "Faktor", "Layout", "GOÄ", "Fallprofil"]:
        v = metrics.get(k)
        if not v or not v["n"]:
            continue
        fixed = (
            k == "Layout"
            and len(report.get("selected_layouts") or []) == 1
            or k == "Rechnungsdatum"
            and settings.get("issue")
            or k == "Zahlungsziel"
            and settings.get("due")
        )
        if v["share"] >= 0.7 and v["n"] >= 5:
            what = f"{v['mode']} · {round(v['share'] * v['n'])} von {v['n']} ({v['share']:.1%})"
            action = {
                "Menge": "Profile mit zulässigen Mengenvarianten gezielt aufnehmen.",
                "Faktor": "Beratungen mit zulässigen Faktoren ergänzen.",
                "Anlass": "Weitere geeignete Profile auswählen.",
                "Layout": "Weitere Layouts testen.",
            }.get(k, "Einstellungen und verfügbare Fälle prüfen.")
            note(
                k,
                what,
                "Ein konstanter Tipp trifft häufig.",
                "Absichtlich festgelegt. Für Transfertests separat variieren." if fixed else action,
                "Hinweis" if fixed else "Warnung",
            )
    for k, v in corr.items():
        if v is not None and v >= 0.4:
            note(
                k,
                f"Zusammenhang {v:.2f}",
                "Ein Modell könnte indirekte Hinweise nutzen.",
                "Gruppen separat testen und mit dem Plan abgleichen.",
                "Hinweis",
            )
    if extras["Material"]:
        groups = set(x for x, y in zip(columns["Fachrichtung"], columns["Material"]) if y)
        if len(groups) == 1:
            note(
                "Material",
                f"{extras['Material']} Belege nur in {next(iter(groups))}",
                "Material kann das Fach verraten.",
                "Materialfälle getrennt bewerten. Keine Leistungen erfinden.",
                "Hinweis",
            )
    for key, actual in [("profiles", profiles), ("codes", codes)]:
        cov = coverage(eligible.get(key), actual)
        if cov and cov["missing"]:
            note(
                "Fallprofile" if key == "profiles" else "GOÄ",
                f"{len(cov['missing'])} fehlen",
                "Lücken im Test.",
                "Fehlende zulässige Fälle gezielt ergänzen.",
                "Hinweis",
            )
    return dict(
        distributions={
            k: dict(Counter(fields[k]))
            for k in (
                "Fachrichtung",
                "Layout",
                "Besuche",
                "Positionen",
                "Faktor",
                "Menge",
                "Anlass",
                "Fallprofil",
            )
        },
        treatment_range=[min(fields["Leistungstag"]), max(fields["Leistungstag"])] if n else [],
        fields=metrics,
        extras=dict(extras),
        correlations=corr,
        profiles=coverage(eligible.get("profiles"), profiles),
        codes=coverage(eligible.get("codes"), codes),
        counts=dict(codes),
        findings=findings,
        duplicates=n - len(duplicate),
        multipage=report.get("multipage"),
        n=n,
    )


def baseline(source, seed=42):
    groups = defaultdict(list)
    for r, d in records(source):
        group = tuple(sorted(l["code"] for l in d["line_items"]))
        groups[group].append(
            (d["patient_number"], d["issue_date"], [(l["factor"], l["quantity"]) for l in d["line_items"]])
        )
    if len(groups) < 2:
        return None
    keys = list(groups)
    Random(seed).shuffle(keys)
    cut = max(1, len(keys) // 4)
    test = [r for k in keys[:cut] for r in groups[k]]
    people = {r[0] for r in test}
    train = [r for k in keys[cut:] for r in groups[k] if r[0] not in people]
    if not train:
        return None
    result = []
    for field, values in [
        ("Rechnungsdatum", lambda rows: [r[1] for r in rows]),
        ("Faktor", lambda rows: [l[0] for r in rows for l in r[2]]),
        ("Menge", lambda rows: [l[1] for r in rows for l in r[2]]),
    ]:
        mode = Counter(values(train)).most_common(1)[0][0]
        y = values(test)
        result.append(
            dict(
                Feld=field, Tipp=mode, Treffer=y.count(mode), Testwerte=len(y), Anteil=y.count(mode) / len(y)
            )
        )
    return dict(train=len(train), test=len(test), rows=result, seed=seed)


def generic(rows):
    return {
        k: stats(
            [
                json.dumps(r[k], sort_keys=True, ensure_ascii=False)
                if isinstance(r.get(k), (list, dict))
                else r.get(k)
                for r in rows
            ]
        )
        for k in sorted(set().union(*(r.keys() for r in rows)))
    }


def aligned_baseline(source, ids, details):
    """Compare only matched service rows. Hold out the entire selected sample."""
    from decimal import Decimal

    selected = set(ids)

    def key(d):
        return d["patient_number"], tuple(sorted(l["code"] for l in d["line_items"]))

    people, groups = set(), set()
    pool = []
    for r, d in records(source):
        person, group = key(d)
        if r["invoice_number"] in selected:
            people.add(person)
            groups.add(group)
        else:
            pool.append((person, group, [(x["quantity"], x["factor"]) for x in d["line_items"]]))
    train = [lines for person, group, lines in pool if person not in people and group not in groups]
    matched = [row for detail in details for row in detail["rows"] if row["reference"] and row["prediction"]]
    if not matched or not train:
        return None
    results = []
    for i, field in enumerate(("quantity", "factor")):
        freq = Counter(Decimal(str(x[i])) for doc in train for x in doc)
        mode = freq.most_common(1)[0][0]
        hits = defaultdict(list)
        for row in matched:
            hits[Decimal(str(row["reference"][field]))].append(field not in row["errors"])
        n = len(matched)
        baseline = len(hits[mode]) / n if mode in hits else 0
        actual = sum(sum(v) for v in hits.values()) / n
        rare = [x for k, values in hits.items() if freq[k] <= 2 for x in values]
        results.append(
            dict(
                field=field,
                mode=str(mode),
                baseline=baseline,
                actual=actual,
                delta_pp=round(100 * (actual - baseline), 2),
                macro=mean(mean(v) for v in hits.values()),
                rare=mean(rare) if rare else None,
                rare_n=len(rare),
                recall={str(k): mean(v) for k, v in hits.items()},
            )
        )
    return dict(train=len(train), aligned=len(matched), results=results)
