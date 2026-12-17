"""Bounded natural-language planning and replay of materialized invoice plans."""
import hashlib
import json
import re
from collections import Counter
from dataclasses import replace
from datetime import date
from decimal import Decimal
from functools import lru_cache
from itertools import islice
from pathlib import Path
from typing import Literal
from urllib.request import Request

from pydantic import Field, create_model, model_validator

from invoice_gen.case_profiles import ProfileModel, Service, Visit, VisitProfile, compile_visits
from invoice_gen.catalog import ServiceOffering
from invoice_gen.official_schedule import official_schedule
from invoice_gen.pricing import einfachsatz_from_points
from invoice_gen.training_plan import _request_json

DATA = Path(__file__).resolve().parents[1] / "data"
CONFIG = json.loads((DATA/"request_areas.json").read_bytes())
MODE = Literal["verified", "experimental"]


def installed_models():
    data = _request_json(Request("http://127.0.0.1:11434/api/tags"), "Ollama", timeout=3)
    return {m["name"]:m.get("digest","") for m in data["models"] if m.get("name") and not m.get("remote_model") and not m.get("remote_host")
            and not m["name"].lower().endswith((":cloud","-cloud"))}


def canonical(value):
    name = value.strip().casefold()
    for area, cfg in CONFIG["areas"].items():
        if name in {a.casefold() for a in [area,*cfg["aliases"]]}:
            return area
    return value.strip()


def experimental_catalog(catalog):
    existing = catalog.by_code()
    extras = []
    for cfg in CONFIG["areas"].values():
        for code in cfg.get("snapshot_codes", []):
            pos = official_schedule()["by_code"].get(code)
            if pos and pos["points"] and pos["description"] and code not in existing:
                extras.append(ServiceOffering(code,pos["description"],einfachsatz_from_points(pos["points"]),
                                             Decimal(1),Decimal(1),"exam",False,pos["points"]))
    return replace(catalog,services=(*catalog.services,*extras))


def capabilities(catalog,library):
    from invoice_gen.training import training_offerings
    pools = training_offerings(catalog,library)
    catalog = experimental_catalog(catalog).by_code()
    result = {name:dict(status="supported", codes=codes,
                        reason="Диагностика по настроенным профилям, одна процедура за визит.")
              for name,codes in pools.items()}
    modules = json.loads((DATA/"outpatient_modules.json").read_bytes())["modules"]
    for area,cfg in CONFIG["areas"].items():
        codes = {c:catalog[c].description for c in cfg.get("snapshot_codes",[]) if c in catalog}
        if codes:
            result[area] = dict(status="partial",codes=codes,reason="В снимке есть позиции с баллами. Для этой области доступен только экспериментальный режим.")
        elif cfg.get("module") in modules:
            result[area] = dict(status="partial",codes={},reason="Есть отдельная когорта пациентов. Для планировщика счетов профиль услуг отсутствует.")
    return result


def support(name,registry):
    entry = registry.get(canonical(name),dict(status="unsupported",codes={},reason="Отсутствует настроенная привязка области к услугам и проверкам."))
    return dict(**entry, alternatives=[n for n,v in registry.items() if v["status"]=="supported"])


def reference_matches(query,limit=8):
    """Reference-only search; a hit never enables an area or combination."""
    words = [w for w in re.findall(r"[a-zäöüß]{4,}",query.casefold()) if w not in {"goae","goä"}]
    code = re.fullmatch(r"(?:go[äa]e?\s*)?(\d+)",query.strip(),re.I)
    hits = []
    for pos in official_schedule()["by_code"].values():
        description = pos.get("description","").casefold()
        if (code and pos["code"]==code[1]) or (words and all(w in description for w in words)):
            hits.append({k:pos[k] for k in ("code","description","points","section")})
            if len(hits)==limit:
                break
    return hits


class Allocation(ProfileModel):
    area: str = Field(min_length=1,max_length=100)
    count: int = Field(ge=1,le=10000)


class Brief(ProfileModel):
    total: int = Field(ge=1,le=10000)
    allocations: list[Allocation] = Field(min_length=1,max_length=50)
    min_visits: int = Field(ge=1,le=8)
    max_visits: int = Field(ge=1,le=8)

    @model_validator(mode="after")
    def consistent(self):
        names = [canonical(a.area).casefold() for a in self.allocations]
        if len(set(names)) != len(names):
            raise ValueError("Одна область указана несколько раз.")
        if sum(a.count for a in self.allocations) != self.total:
            raise ValueError("Сумма по областям отличается от общего числа счетов.")
        if self.min_visits > self.max_visits:
            raise ValueError("Минимум визитов больше максимума.")
        return self


class Interpretation(ProfileModel):
    brief: Brief | None
    clarification: str


def explicit_brief(text):
    """Parse an explicit Russian allocation without letting the model change its arithmetic."""
    match = re.search(r"(\d+)\s+(?:синтетических\s+)?сч[её]т[а-я]*\s*:\s*([^.!?;]+)",text,re.I)
    if not match:
        return None
    entries = re.split(r"\s*,\s*|\s+и\s+(?=\d)", match[2].strip())
    allocations = []
    for entry in entries:
        item = re.fullmatch(r"(\d+)\s+по\s+([\w-]+(?: [\w-]+){0,3})",entry,re.I)
        if not item or " и " in item[2].lower():
            return None
        allocations.append(Allocation(area=canonical(item[2]),count=int(item[1])))
    tail = text[match.end():].casefold().replace("ё","е")
    for word,num in {"одного":1,"одному":1,"двух":2,"трех":3,"четырех":4,"пяти":5,
                     "шести":6,"семи":7,"восьми":8}.items():
        tail = re.sub(r"\b"+word+r"\b",str(num),tail)
    span = re.search(r"(?:от\s+)?(\d+)\s*(?:до|[-–])\s*(\d+)\s+визит",tail)
    single = re.search(r"(?:по\s+)?(\d+)\s+визит",tail)
    if span:
        bounds = (int(span[1]),int(span[2]))
    elif single:
        bounds = (int(single[1]),int(single[1]))
    elif "визит" in tail:
        return None
    else:
        bounds = (1,3)
    if any(w in tail for w in ("кроме","вместо","добав","исключ","помен","еще","также по")):
        return None
    return Brief(total=int(match[1]),allocations=allocations,min_visits=bounds[0],max_visits=bounds[1])


def interpret(text,select,registry):
    if not text.strip():
        raise ValueError("Опишите нужную партию.")
    if (explicit := explicit_brief(text)) is not None:
        return explicit
    if select is None:
        raise ValueError("Для разбора свободной формулировки запустите модель или укажите точные квоты в формате «5 счетов: 5 по кардиологии».")
    messages = [{"role":"system","content":"Parse the user's request literally. Preserve unknown area names. Never repair inconsistent numbers. If quantities or areas are ambiguous ask in clarification with brief=null. Suggest a distribution only if explicitly asked. Default visits 1 to 3. Use integer counts. Use an empty clarification string for a complete request. Available areas: "+", ".join(registry)},
                {"role":"user","content":text}]
    parsed = Interpretation.model_validate(select(messages,Interpretation))
    if parsed.clarification or parsed.brief is None:
        raise ValueError(parsed.clarification or "Уточните распределение по областям.")
    brief = parsed.brief
    # Explicit totals and named quotas take precedence over a model's interpretation.
    total = re.search(r"(\d+)\s+(?:синтетических\s+)?(?:сч[её]т\w*|invoices?\b|Rechnungen\b)",text,re.I)
    if total and int(total[1]) != brief.total:
        raise ValueError("Модель изменила указанное общее число счетов.")
    quotas = {canonical(a.area).casefold():a.count for a in brief.allocations}
    for n,name in re.findall(r"(\d+)\s+по\s+([\w-]+)",text,re.I):
        if quotas.get(canonical(name).casefold()) != int(n):
            raise ValueError("Уточните распределение: модель изменила область или количество — "+name)
    return Brief.model_validate({**brief.model_dump(),"allocations":[dict(area=canonical(a.area),count=a.count) for a in brief.allocations]})


class Proposed(ProfileModel):
    area: str = Field(min_length=1,max_length=100)
    description: str = Field(min_length=3,max_length=160)
    visits: list[Visit] = Field(min_length=1,max_length=8)


class Group(ProfileModel):
    plans: list[Proposed] = Field(min_length=1,max_length=3)


class Recipe(ProfileModel):
    version: Literal["request-v1"] = "request-v1"
    request: str = Field(min_length=1,max_length=10000)
    brief: Brief
    mode: MODE
    start: date
    end: date
    seed: int
    delivery: Literal["both","pdf","json"] = "both"
    ages: list[int] = Field(default_factory=lambda:[18,90],min_length=2,max_length=2)
    layouts: list[str] | None = None
    provider: str
    model: str
    model_revision: str
    rules: dict
    plans: list[Proposed] = Field(default_factory=list,max_length=10000)
    history: list[dict] = Field(default_factory=list)
    refinements: dict[str,str] = Field(default_factory=dict)


@lru_cache(maxsize=1)
def rule_versions():
    files = ("service_catalog.json","goae_schedule.json","demo_scenarios.json","ent_audiometry_rules.json","request_areas.json")
    diagnostics = json.loads((DATA/"demo_scenarios.json").read_bytes())["diagnostics"]
    provenance = [
        dict(id=ident,source=source,version=diagnostics["source_build"],reviewed=diagnostics["review_date"],status=status)
        for ident,source,status in [
            ("tariff-points-and-rounding",diagnostics["source"],"implemented"),
            ("consultation-once",diagnostics["source"],"implemented"),
            ("encounter-exclusions",diagnostics["source"],"implemented"),
            ("diagnostic-simple-rate",diagnostics["factor_source"],"restricted project profile"),
            ("one-exam-per-day","invoice_gen/case_profiles.py:compile_visits","synthetic design constraint"),
            ("experimental-specialty-applicability","data/request_areas.json","unverified"),
        ]
    ]
    provenance[-1].update(reviewed=None,version=CONFIG["version"])
    return dict(version=CONFIG["version"],source=official_schedule()["source"],provenance=provenance,
                policies={"verified":"Reviewed project diagnostic pools; one examination per visit, optional first consultation.",
                          "experimental":"Tariff points only; applicability and specialty combinations unverified."},
                inputs={f:hashlib.sha256((DATA/f).read_bytes()).hexdigest() for f in files})


def eligible(area,mode,registry):
    cap = support(area,registry)
    if not cap["codes"] or (mode=="verified" and cap["status"]!="supported"):
        raise ValueError(f"{area}: {cap['reason']} Доступные направления: "+", ".join(cap["alternatives"]))
    return cap["codes"]


def check_settings(recipe,registry):
    span = (recipe.end-recipe.start).days
    if not 0 <= span <= 180 or recipe.brief.max_visits > span+1:
        raise ValueError("Период должен вмещать визиты и не превышать 180 дней.")
    iso_dates = re.findall(r"\b\d{4}-\d{2}-\d{2}\b",recipe.request)
    if len(iso_dates)==2 and iso_dates != [recipe.start.isoformat(),recipe.end.isoformat()]:
        raise ValueError("Даты в описании и в полях периода расходятся. Согласуйте их до генерации.")
    if recipe.rules != rule_versions():
        raise ValueError("Версия правил или каталогов изменилась. Подготовьте новый план.")
    for a in recipe.brief.allocations:
        eligible(a.area,recipe.mode,registry)


def compile_one(plan,area,recipe,catalog,registry):
    if plan.area != area or not recipe.brief.min_visits <= len(plan.visits) <= recipe.brief.max_visits:
        raise ValueError("Ошибка области или числа визитов: "+area)
    if max(v.day for v in plan.visits) > (recipe.end-recipe.start).days:
        raise ValueError("Дата визита выходит за период.")
    codes = eligible(area,recipe.mode,registry)
    if registry[area]["status"]=="partial" and any(len(v.services)!=1 or v.services[0].code=="1" for v in plan.visits):
        raise ValueError("Для экспериментальной области разрешена одна тарифная позиция на визит.")
    signature = json.dumps(plan.model_dump(),ensure_ascii=False,sort_keys=True)
    key = "ai_"+hashlib.sha256(signature.encode()).hexdigest()[:16]
    profile = VisitProfile(id=key,title=plan.description,label=plan.description,description=plan.description,
                           specialty=area,visits=plan.visits)
    return compile_visits(profile,catalog,{area:codes})


def response_schema(area,codes,brief,n,consultation):
    # Limit the decoding grammar as well as validating the eventual document.
    line = create_model("Exam",__base__=ProfileModel,code=(Literal[tuple(codes)],...),
                        quantity=(Literal[1],...),factor=(Literal["1.0"],...))
    visit = create_model("ExamVisit",__base__=ProfileModel,day=(int,Field(ge=0,le=180)),
                         services=(list[line],Field(min_length=1,max_length=1)))
    proposal = create_model("AreaPlan",__base__=ProfileModel,area=(Literal[area],...),
                            description=(str,Field(min_length=3,max_length=160)),
                            first_consultation=(bool if consultation else Literal[False],...),
                            visits=(list[visit],Field(min_length=brief.min_visits,max_length=brief.max_visits)))
    return create_model("AreaGroup",__base__=ProfileModel,plans=(list[proposal],Field(min_length=n,max_length=n)))


def propose(recipe,area,n,select,catalog,registry):
    check_settings(recipe,registry)
    if not 1 <= n <= 3 or area not in {a.area for a in recipe.brief.allocations}:
        raise ValueError("Некорректная группа планирования.")
    codes = eligible(area,recipe.mode,registry)
    context = dict(request=recipe.request,area=area,number_of_plans=n,visit_range=[recipe.brief.min_visits,recipe.brief.max_visits],
                   max_day=(recipe.end-recipe.start).days,codes={c:d[:180] for c,d in codes.items()},
                   optional_first_consultation=registry[area]["status"]=="supported",mode=recipe.mode,
                   refinement=recipe.refinements.get(area,""),
                   previous_sequences=[[v.model_dump() for v in p.visits] for p in
                                       islice((p for p in reversed(recipe.plans) if p.area==area),2)])
    instructions = ("Create exactly number_of_plans synthetic digital invoice plans ONLY for area (copy its exact name). "
                    "German brief neutral description, no patient details or medical advice. Vary services and visit counts. "
                    "First day 0, subsequent days strictly increasing. One listed code per visit, integer quantity 1, factor string '1.0'. "
                    "Only if optional_first_consultation=true you may add code '1' on day 0. No prices.")
    schema = response_schema(area,codes,recipe.brief,n,context["optional_first_consultation"])
    example = {"plans":[{"area":area,"description":"Synthetische Leistungsaufstellung",
                          "first_consultation":False,"visits":[{"day":0,"services":[{"code":next(iter(codes)),
                                                                                 "quantity":1,"factor":"1.0"}]}]}]}
    instructions += " Use first_consultation for any consultation. Put only the examination in services. Example of shape: "+json.dumps(example)
    for attempt in range(1,4):
        raw = None
        try:
            raw = select([{"role":"system","content":instructions},{"role":"user","content":json.dumps(context,ensure_ascii=False)}],schema)
            parsed = schema.model_validate(raw)
            proposals = []
            for item in parsed.plans:
                plan = Proposed.model_validate(item.model_dump(exclude={"first_consultation"}))
                if item.first_consultation:
                    plan.visits[0].services.insert(0,Service(code="1",quantity=1,factor="1.0"))
                proposals.append(plan)
            group = Group(plans=proposals)
            for plan in group.plans:
                compile_one(plan,area,recipe,catalog,registry)
            recipe.history.append(dict(area=area,attempt=attempt,accepted=n))
            return group.plans
        except ValueError as exc:
            context["validation_error"] = str(exc)[:1800]
            recipe.history.append(dict(area=area,attempt=attempt,error=context["validation_error"],proposal=raw))
    raise ValueError("План отклонён после трёх попыток. "+context["validation_error"])


def materialize(recipe,catalog,library):
    registry = capabilities(catalog,library)
    check_settings(recipe,registry)
    expected = {a.area:a.count for a in recipe.brief.allocations}
    if Counter(p.area for p in recipe.plans) != expected:
        raise ValueError("Число готовых планов не соответствует квотам.")
    catalog = experimental_catalog(catalog) if recipe.mode=="experimental" else catalog
    profiles, stream = {}, []
    for proposal in recipe.plans:
        p = compile_one(proposal,proposal.area,recipe,catalog,registry)
        profiles[p["id"]] = p
        stream.append((proposal.area,p["consult"],p["codes"],p["id"]))
    return catalog,profiles,stream,{area:eligible(area,recipe.mode,registry) for area in expected}
