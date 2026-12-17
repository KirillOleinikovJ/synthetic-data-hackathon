import json
from pathlib import Path
from decimal import Decimal
from typing import Literal
from invoice_gen.pricing import einfachsatz_from_points
from random import Random

from pydantic import BaseModel, ConfigDict, Field

from invoice_gen.training_plan import TrainingPlan


class CaseSelection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    case_ids: list[str] = Field(min_length=1)


def read_plan(data):
    payload = json.loads(data)
    if isinstance(payload,dict) and payload.get("version") == "request-v1":
        from invoice_gen.request_planner import Recipe
        return Recipe.model_validate_json(data)
    if isinstance(payload, dict) and "case_ids" in payload:
        return CaseSelection.model_validate(payload)
    return TrainingPlan.model_validate(payload)


class ProfileModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


class LegacyProfile(ProfileModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]+$")
    title: str = Field(min_length=1)
    label: str = Field(min_length=1)
    specialty: str = Field(min_length=1)
    days: list[int] = Field(min_length=1, max_length=8)
    codes: list[str] = Field(min_length=1, max_length=8)
    consult: bool


class Service(ProfileModel):
    code: str = Field(pattern=r"^[0-9]+$")
    quantity: int = Field(ge=1, le=1)
    factor: str = Field(pattern=r"^(1|1[.]0|1[.]8|2[.]3)$")


class Visit(ProfileModel):
    day: int = Field(ge=0, le=180)
    services: list[Service] = Field(min_length=1, max_length=2)


class VisitProfile(ProfileModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]+$")
    title: str = Field(min_length=1)
    label: str = Field(min_length=1)
    description: str = Field(min_length=1)
    specialty: str = Field(min_length=1)
    visits: list[Visit] = Field(min_length=1, max_length=8)


class VisitLibrary(ProfileModel):
    version: Literal[2]
    cases: list[VisitProfile] = Field(min_length=1)


def compile_visits(profile, catalog, offerings):
    days = [v.day for v in profile.visits]
    if days[0] != 0 or days != sorted(set(days)):
        raise ValueError(f"{profile.id}: expected distinct increasing days starting at zero")
    services = catalog.by_code()
    exams = []
    consult = False
    for visit in profile.visits:
        codes = [line.code for line in visit.services]
        diagnostic = [code for code in codes if code != "1"]
        # The reviewed diagnostic pools allow one examination per encounter
        # and a single accompanying consultation in the first encounter.
        if len(diagnostic) != 1 or ("1" in codes and visit.day != 0):
            raise ValueError(f"{profile.id}: unsupported service combination on day {visit.day}")
        for line in visit.services:
            item = services.get(line.code)
            if (not item or not item.description or not item.points or
                    einfachsatz_from_points(item.points) != item.einfachsatz_eur):
                raise ValueError(f"{profile.id}: incomplete tariff for {line.code}")
            if line.code != "1" and (line.code not in offerings.get(profile.specialty,{})
                                     or Decimal(line.factor) != 1):
                raise ValueError(f"{profile.id}: unsupported examination or factor: {line.code}")
            if Decimal(line.factor) > item.max_factor:
                raise ValueError(f"{profile.id}: factor exceeds catalog limit")
        exams.extend(diagnostic)
        consult |= "1" in codes
    return dict(**profile.model_dump(), days=days, codes=exams, consult=consult)


def case_profiles(catalog, library, offerings):
    folder = Path(__file__).resolve().parents[1] / "data"
    records = json.loads((folder/"training_cases.json").read_bytes())
    records = [LegacyProfile.model_validate(row).model_dump() for row in records]
    for row in records:
        days = row["days"]
        if (not days or any(type(d) is not int or not 0 <= d <= 180 for d in days)
                or days != sorted(set(days)) or days[0] != 0 or len(days) > 8
                or len(days) != len(row["codes"]) or set(row["codes"]) - offerings.get(row["specialty"], {}).keys()):
            raise ValueError(f"Invalid visit profile {row['id']}")
    expanded = VisitLibrary.model_validate_json((folder/"diagnostic_visits.json").read_bytes())
    records.extend(compile_visits(p, catalog, offerings) for p in expanded.cases)
    for profile in library.scenarios:
        if profile.materials:
            days = sorted({c.day for step in profile.event_steps for c in step.choices})
            records.append(dict(id=profile.id, title=profile.label, specialty=profile.specialty or catalog.specialty,
                                days=days, surgery=True, codes=sorted(profile.allowed_codes())))
    result = {r["id"]: r for r in records}
    if len(result) != len(records):
        raise ValueError("Duplicate case ID")
    return result


def choose_cases(case_ids, profiles, specialties, max_visits, span, select, request):
    allowed = {k: profiles[k] for k in case_ids if k in profiles}
    if (len(allowed) != len(case_ids) or not allowed or any(
        p["specialty"] not in specialties or len(p["days"]) > max_visits or max(p["days"]) > span
        for p in allowed.values()
    )):
        raise ValueError("Проверьте выбранные случаи, специальности, число визитов и длительность периода.")
    if not select:
        return CaseSelection(case_ids=list(allowed)), 0
    if not request.strip():
        raise ValueError("Введите запрос для ИИ.")
    data = {"request": request, "eligible_cases": list(allowed.values())}
    for attempt in range(1, 4):
        try:
            result = CaseSelection.model_validate(select([
                {"role":"system","content":"Select distinct eligible case IDs matching the user's requested specialties and visit types. Do not generate fees, procedures or diagnoses."},
                {"role":"user","content":json.dumps(data, ensure_ascii=False)}], CaseSelection))
            if len(set(result.case_ids)) != len(result.case_ids) or set(result.case_ids) - allowed.keys():
                raise ValueError("Недопустимый или повторный идентификатор случая")
            return result, attempt
        except ValueError as exc:
            if attempt == 3:
                raise
            data["validation_error"] = str(exc)


def schedule_cases(plan, profiles, count, seed, balance):
    rng = Random(seed)
    groups = {}
    for key in plan.case_ids:
        groups.setdefault(profiles[key]["specialty"] if balance else "", []).append(key)
    buckets = list(groups.values())
    rng.shuffle(buckets)
    for bucket in buckets:
        rng.shuffle(bucket)
    for i in range(count):
        bucket = buckets[i % len(buckets)]
        key = bucket[(i // len(buckets)) % len(bucket)]
        p = profiles[key]
        yield p["specialty"], p.get("consult", False), tuple(p["codes"]), key
