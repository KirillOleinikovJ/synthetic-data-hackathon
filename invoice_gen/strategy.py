"""Synthetic sampling preferences, independent of fees and eligibility."""

from collections import defaultdict
from datetime import date, timedelta
from random import Random
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator

STRATEGIES = ["Ausgewogen", "Realitätsnah", "Grenzfälle"]
NOTE = "Beispielverteilungen – nicht anhand realer Daten kalibriert."


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Literal["sampling-v2"] = "sampling-v2"
    strategy: Literal["Ausgewogen", "Realitätsnah", "Grenzfälle"] = "Ausgewogen"
    saturday: bool = False
    sunday: bool = False
    holidays: list[date] = Field(default_factory=list, max_length=181)
    delay: tuple[int, int] = (0, 10)
    deadline: tuple[int, int] = (10, 30)
    issue: date | None = None
    due: date | None = None
    min_gap: int = Field(1, ge=1, le=180)
    factors: list[Literal["1.0", "1.8", "2.3"]] = Field(
        default_factory=lambda: ["1.0", "1.8", "2.3"], min_length=1, max_length=3
    )
    weights: dict[str, int] = Field(default_factory=dict)
    intervention_percent: int = Field(0, ge=0, le=100)
    target: int = Field(0, ge=0, le=100)
    layout_counts: dict[str, int] = Field(default_factory=dict)

    @model_validator(mode="after")
    def check(self):
        for low, high in (self.delay, self.deadline):
            if not 0 <= low <= high <= 365:
                raise ValueError("Bitte einen gültigen Zeitraum bis 365 Tage wählen.")
        if any(v < 0 or v > 10**9 for v in [*self.weights.values(), *self.layout_counts.values()]):
            raise ValueError("Ungültige Häufigkeiten.")
        if self.issue and self.due and self.issue > self.due:
            raise ValueError("Zahlungsziel vor Rechnungsdatum.")
        return self

    def calendar(self, start, end):
        days = []
        for i in range((end - start).days + 1):
            d = start + timedelta(days=i)
            if (
                (self.issue and d > self.issue)
                or (self.due and not self.issue and d + timedelta(days=self.delay[0]) > self.due)
                or d in self.holidays
            ):
                continue
            if d.weekday() < 5 or d.weekday() == 5 and self.saturday or d.weekday() == 6 and self.sunday:
                if not days or i - days[-1] >= self.min_gap:
                    days.append(i)
        if not days:
            raise ValueError("Kein möglicher Termin. Zeitraum oder Kalender anpassen.")
        return days

    def invoice_dates(self, invoice, rng):
        latest = min(self.delay[1], (self.due - invoice.service_until).days) if self.due else self.delay[1]
        issue = self.issue or invoice.service_until + timedelta(days=rng.randint(self.delay[0], latest))
        due = self.due or issue + timedelta(days=rng.randint(*self.deadline))
        if issue < invoice.service_until or due < issue:
            raise ValueError("Rechnungsdatum oder Zahlungsziel liegt zu früh.")
        return invoice.model_copy(update=dict(issue_date=issue, payment_due_date=due))

    def layouts(self, layouts, n, rng):
        if self.layout_counts:
            if set(self.layout_counts) != set(layouts) or sum(self.layout_counts.values()) != n:
                raise ValueError("Layoutmengen und Rechnungsanzahl stimmen nicht überein.")
            items = [k for k, num in self.layout_counts.items() for _ in range(num)]
        elif self.strategy == "Realitätsnah":
            weights = self.weights or {k: 1 for k in layouts}
            if set(weights) != set(layouts) or not sum(weights.values()):
                raise ValueError("Häufigkeiten für alle gewählten Layouts angeben.")
            items = rng.choices(layouts, weights=[weights[k] for k in layouts], k=n)
        else:
            labels = list(layouts)
            rng.shuffle(labels)
            items = [labels[i % len(labels)] for i in range(n)]
        rng.shuffle(items)
        return items


def offsets(days, calendar, rng, count):
    if days is None:
        if len(calendar) < count:
            raise ValueError("Zu wenige zulässige Besuchstage. Zeitraum erweitern.")
        return sorted(rng.sample(calendar, count))
    # Preserve the exact gaps of fixed profiles whenever a shift is possible.
    allowed = set(calendar)
    starts = [d for d in calendar if all(d + v - min(days) in allowed for v in days)]
    if not starts:
        raise ValueError(
            "Fester Besuchsplan passt nicht zum Kalender. Zeitraum oder Wochenendoptionen prüfen."
        )
    shift = rng.choice(starts) - min(days)
    return [v + shift for v in days]


def allocations(plan, quotas, seed, settings):
    from .training import _structures
    from .training_plan import TrainingPlan
    from .medical_v2 import match

    rng = Random(seed + 888)
    result = []
    for i, (area, n) in enumerate(quotas.items()):
        pools = [p for p in plan.pools if p.specialty == area]
        if not pools:
            raise ValueError("Keine zulässige Besuchsfolge für " + area)
        sub = TrainingPlan(pools=pools)
        candidates = list(dict.fromkeys(_structures(sub, Random(seed + i), max(64, n * 3))))
        buckets = defaultdict(list)
        for item in candidates:
            buckets[match(area, item[2])["id"]].append(item)
        chosen = []
        if settings.strategy == "Realitätsnah":
            # Synthetic preference for shorter sequences. No clinical frequency claim.
            chosen = rng.choices(candidates, weights=[1 / len(x[2]) ** 2 for x in candidates], k=n)
        elif settings.strategy == "Grenzfälle":
            ranked = sorted(
                candidates, key=lambda x: (len(x[2]), len(x[2]) - len(set(x[2])), x[1]), reverse=True
            )
            chosen = [ranked[j % len(ranked)] if j % 5 else ranked[-1 - j % len(ranked)] for j in range(n)]
        else:
            groups = list(buckets.values())
            rng.shuffle(groups)
            for group in groups:
                rng.shuffle(group)
                group.sort(key=lambda x: len(x[2]), reverse=True)
            seen = set()
            looked_for_sets = False
            while groups and len(chosen) < n:
                if (
                    not looked_for_sets
                    and len(chosen) >= len(buckets)
                    and len(seen) * 100 < settings.target * n
                ):
                    looked_for_sets = True
                    # Keep one representative per unseen set. Defer repeats until
                    # the target or the finite candidate pool is exhausted.
                    unique = {}
                    for group in groups:
                        for item in group:
                            key = frozenset(item[2])
                            if key not in seen:
                                unique.setdefault(key, item)
                    needed = (settings.target * n + 99) // 100 - len(seen)
                    extra = rng.sample(list(unique.values()), min(needed, len(unique)))
                    chosen.extend(extra)
                    taken = set(extra)
                    groups = [[x for x in group if x not in taken] for group in groups]
                    groups = [group for group in groups if group]
                    seen.update(frozenset(x[2]) for x in extra)
                    if len(chosen) == n:
                        break
                active = []
                for group in groups:
                    idx = -1
                    pick = group.pop(idx)
                    chosen.append(pick)
                    if len(chosen) <= len(buckets):
                        rng.shuffle(group)
                    seen.add(frozenset(pick[2]))
                    if group:
                        active.append(group)
                    if len(chosen) == n:
                        break
                groups = active
            while len(chosen) < n:
                chosen.append(candidates[len(chosen) % len(candidates)])
        result.extend((*x, None) for x in chosen)
    rng.shuffle(result)
    return result


def eligible(plan, profiles, areas, library):
    from .training_plan import TrainingPlan
    from .medical_v2 import scenarios

    codes = set()
    ids = set()
    if isinstance(plan, TrainingPlan):
        for p in plan.pools:
            if p.specialty not in areas:
                continue
            if p.consultation:
                codes.add("1")
            for v in p.visits:
                codes.update(v.codes)
            for lead in p.visits[0].codes:
                for repeat in (False, True):
                    possible = any(lead in v.codes for v in p.visits[1:])
                    forced = any(set(v.codes) == {lead} for v in p.visits[1:])
                    if repeat and not possible or not repeat and forced and (lead, True) in scenarios():
                        continue
                    if (lead, repeat) in scenarios():
                        ids.add(scenarios()[lead, repeat]["id"])
    else:
        for key in getattr(plan, "case_ids", []) or profiles:
            p = profiles[key]
            if p["specialty"] not in areas:
                continue
            ids.add(key)
            if p.get("surgery"):
                codes.update(library.by_id(key).allowed_codes())
            else:
                codes.update(p["codes"])
                if p.get("consult"):
                    codes.add("1")
    return dict(codes=sorted(codes), profiles=sorted(ids))


def select_slots(stream, slots, seed, percent):
    from .medical_v2 import match

    indices = list(slots)
    Random(seed + 777).shuffle(indices)
    seen = set()
    spare = []
    for i in indices:
        area, _, codes, _ = stream[i]
        key = match(area, codes)["id"]
        if key in seen:
            spare.append(i)
        seen.add(key)
    remaining = set(indices) - set(spare)
    return set((spare + sorted(remaining))[: round(len(indices) * percent / 100)])
