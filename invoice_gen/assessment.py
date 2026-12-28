"""Distinguish source constraints, plan settings, observations and evidence."""


def compare(r, a):
    req = r.get("requirements") or {}
    cfg = r.get("sampling")
    if not isinstance(cfg, dict):
        cfg = {}
    rows = []

    def add(label, want, plan, actual, ok=None, mode="Exakt", quota=False):
        delta = None
        pp = None
        if quota and type(want) == int and type(actual) == int:
            delta = actual - want
            if req.get("count") and a["n"]:
                pp = round(100 * (actual / a["n"] - want / req["count"]), 2)

        def fmt(x):
            return "Nicht angegeben" if x is None else str(x)

        rows.append(
            {
                "Merkmal": label,
                "Anforderung": fmt(want),
                "Plan": fmt(plan),
                "Ist": fmt(actual),
                "Art": mode,
                "Differenz": delta,
                "Prozentpunkte": pp,
                "Bewertung": "Nicht geprüft" if ok is None else "Erfüllt" if ok else "Abweichung",
            }
        )

    add(
        "Dokumente",
        req.get("count"),
        r["count"],
        a["n"],
        a["n"] == req["count"] if req.get("count") else None,
    )
    for field, wants, plans in [
        ("Fachrichtung", req.get("quotas") or {}, r.get("quotas") or {}),
        ("Layout", cfg.get("layout_counts") or {}, cfg.get("layout_counts") or {}),
    ]:
        dist = a["distributions"][field]
        for name in sorted(set(dist) | set(plans) | set(wants)):
            n = dist.get(name, 0)
            target = wants.get(name)
            ok = n == target if target is not None else None
            if name in plans and plans[name] != n:
                ok = False
            add(name, target, plans.get(name), n, ok, quota=True)
    for name, obj, plan in [
        ("Fachrichtungen", req.get("areas"), r.get("quotas")),
        ("Layouts", req.get("layouts"), r.get("selected_layouts")),
    ]:
        actual = sorted(a["distributions"]["Layout" if name == "Layouts" else "Fachrichtung"])
        add(name, obj or None, list(plan) if plan else None, actual, set(actual) == set(obj) if obj else None)
    for key, lo, hi, plan in [
        ("Besuche", req.get("minimum"), req.get("maximum"), r.get("max_visits")),
        ("Alter", None, None, [r.get("age_min"), r.get("age_max")]),
        ("Leistungstag", *(req.get("dates") or [None, None]), [r.get("period_start"), r.get("period_end")]),
    ]:
        v = a["fields"][key]
        actual = a["treatment_range"] if key == "Leistungstag" else [v["min"], v["max"]]
        ok = None if not lo and not hi else (not lo or actual[0] >= lo) and (not hi or actual[1] <= hi)
        if key == "Besuche" and plan and actual[1] > plan:
            ok = False
        if isinstance(plan, list) and all(plan) and (actual[0] < plan[0] or actual[1] > plan[1]):
            ok = False
        add(key, [lo, hi] if lo or hi else None, plan, actual, ok, "Grenzen")
    if req.get("repeat"):
        count = a["extras"]["Wiederholte Untersuchung"]
        add("Wiederholte Untersuchung", 1, None, count, count >= 1, "Mindestens")
    for key, label in [("issue", "Rechnungsdatum"), ("due", "Zahlungsziel")]:
        if cfg.get(key):
            v = a["fields"][label]
            add(
                label,
                cfg[key],
                cfg[key],
                v["mode"] if v["constant"] else "Verschieden",
                v["constant"] and v["mode"] == cfg[key],
            )
    codes = req.get("codes")
    add(
        "GOÄ-Ziffern",
        codes or None,
        len(a["codes"]["eligible"]) if a["codes"] else None,
        len(a["counts"]),
        not set(codes) - a["counts"].keys() if codes else None,
        "Mindestens",
    )
    add(
        "Fallprofile",
        None,
        len(a["profiles"]["eligible"]) if a["profiles"] else None,
        a["fields"]["Fallprofil"]["distinct"],
        None,
        "Abdeckung",
    )
    if cfg.get("intervention_percent"):
        add(
            "Materialfälle",
            None,
            str(cfg["intervention_percent"]) + " % der Augenheilkunde",
            a["extras"]["Material"],
            None,
            "Ziel",
        )
    if cfg.get("weights"):
        for layout, w in cfg["weights"].items():
            add(
                layout,
                None,
                f"{w / sum(cfg['weights'].values()):.1%}",
                f"{a['distributions']['Layout'].get(layout, 0) / a['n']:.1%}",
                None,
                "Wahrscheinlichkeit",
            )
    if req.get("free_text") or req.get("issues"):
        add("Weitere Textwünsche", "Manuell abgleichen", None, None, None, "Freitext")
    return rows


CHECKS = {
    "required_fields": "Pflichtfelder",
    "chronology": "Datumsfolge",
    "invoice_amounts": "Berechnung und Summen",
    "goae_catalog_and_rules": "Katalog und Kombinationen",
    "official": "Tarifwerte",
    "profile": "Projektprofil",
    "hash": "Prüfsummen",
    "metadata": "Kennungen und Besuchsfolge",
    "printed_fields": "Gedruckte Kopfdaten",
    "printed_lines": "Gedruckte Positionen",
    "printed_total": "Nummer und Endsumme",
    "files": "Dateibestand und Anzahl",
    "manifest": "Manifest",
    "archive": "ZIP-Archiv",
}


def evidence(report, q):
    n = report["count"]
    result = []
    for key, label in CHECKS.items():
        global_check = key in ("files", "manifest", "archive")
        count = 1 if global_check else n
        info = q.get("evidence", {}).get(key, {})
        passed = info.get("passed", 0)
        failed = info.get("failed", 0)
        checked = passed + failed
        skipped = 0
        if key in ("profile", "printed_lines", "printed_fields"):
            flag = "age_range" if key == "profile" else "line_audit_version"
            skipped = sum(not row.get(flag) for row in report.get("invoices", []))
        missing = max(0, count - skipped - checked)
        status = (
            "Fehler"
            if failed
            else "Nicht anwendbar"
            if skipped == count
            else "Nicht geprüft"
            if not checked
            else "Nachweis fehlt"
            if missing
            else "Bestanden"
        )
        result.append(
            {
                "Prüfung": label,
                "Einheit": "Datensatz" if global_check else "Beleg",
                "Status": status,
                "Anwendbar": count - skipped,
                "Geprüft": checked,
                "Bestanden": passed,
                "Fehler": failed,
                "Übersprungen": skipped,
                "Ohne Nachweis": missing,
            }
        )
    return result
