import json
from pathlib import Path
from random import Random

from pydantic import BaseModel, ConfigDict, Field

from invoice_gen.training_plan import TrainingPlan


class CaseSelection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    case_ids: list[str] = Field(min_length=1)


def read_plan(data):
    payload = json.loads(data)
    if isinstance(payload, dict) and "case_ids" in payload:
        return CaseSelection.model_validate(payload)
    return TrainingPlan.model_validate(payload)


def case_profiles(catalog, library, offerings):
    path = Path(__file__).resolve().parents[1] / "data/training_cases.json"
    records = json.loads(path.read_text(encoding="utf-8"))
    for row in records:
        days = row["days"]
        if (not days or days != sorted(set(days)) or days[0] != 0
                or len(days) != len(row["codes"]) or set(row["codes"]) - offerings[row["specialty"]].keys()):
            raise ValueError(f"Invalid visit profile {row['id']}")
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
