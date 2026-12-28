"""Report content collisions independently of validation and patient identities."""
from collections import Counter
from random import Random


def diversity(rows):
    if not rows or not all(row.get("service_codes_by_visit") for row in rows):
        return None
    ordered, bags, sets, shapes = (Counter() for _ in range(4))
    examples = {}
    for row in rows:
        visits = tuple(tuple(v) for v in row["service_codes_by_visit"])
        bag = tuple(sorted(c for v in visits for c in v))
        core = tuple(sorted(set(bag) - {"1"}))
        ordered[row["specialty"], visits] += 1
        shapes[tuple(map(len, visits))] += 1
        bags[bag] += 1
        sets[core] += 1
        ids = examples.setdefault(core, [])
        if len(ids) < 3:
            ids.append(row["invoice_number"])
    n = len(rows)
    singletons = sum(count == 1 for count in sets.values())
    return dict(ordered=len(ordered), combinations=len(bags), core=len(sets),
                singletons=singletons, repeated_documents=n-singletons,
                extra_copies=n-len(sets), shapes=len(shapes),
                common=[dict(codes=" + ".join(codes) or "Nur Beratung", count=count,
                             examples=", ".join(examples[codes]))
                        for codes,count in sets.most_common(8)])


def sample_rows(rows, n, seed=42):
    if n==len(rows):
        return rows
    return Random(seed).sample(rows,n)


def outcomes(score):
    exact=sum(bool(x["correct"]) for x in score["details"])
    return exact,score["success"]-exact,score["attempted"]-score["success"]
