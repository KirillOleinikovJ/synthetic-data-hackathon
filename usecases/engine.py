"""Deterministic, bounded document generation and independent consistency checks."""
from datetime import timedelta, date
from decimal import Decimal, ROUND_HALF_UP
from random import Random

from .spec import Plan


def money(n):
    return str(Decimal(n).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def field_value(f,row,rng,index,plan):
    n=rng.randint(f.low,f.high)
    if f.kind=="Kennung":
        return f"{f.label[:3].upper()}-{index:06d}"
    if f.kind=="Ganzzahl":
        return n
    if f.kind=="Datum":
        return (plan.start+timedelta(days=rng.randint(0,(plan.end-plan.start).days))).isoformat()
    if f.kind=="Betrag":
        return money(Decimal(rng.randint(f.low*100,f.high*100))/100)
    if f.kind=="Auswahl":
        return rng.choice(f.choices)
    if f.kind=="Name":
        return rng.choice(["Jana","Emil","Lea","Mira","Paul","Noah","Aylin","Jörg"])+" Muster"+str(index)
    if f.kind=="Anschrift":
        return f"Beispielweg {rng.randint(1,180)}, 00000 Musterstadt"
    if f.kind=="Fällig am":
        return (date.fromisoformat(row[f.source])+timedelta(days=n)).isoformat()
    a=Decimal(row[f.source])
    if f.kind=="Anteil":
        return money(a*n/100)
    b=Decimal(row[f.second])
    return money(a+b if f.kind=="Summe" else a*b)


def generate(plan: Plan,index:int):
    spec=plan.spec
    rng=Random(f"{plan.seed}:{index}")
    row=dict(id=f"DOC-{index:06d}",version=spec.version,spec_id=spec.id,synthetic=True)
    if spec.layouts:
        row["layout"]=spec.layouts[(index-1)%len(spec.layouts)]
    for f in spec.fields:
        if f.condition and row.get(f.condition)!=f.equals:
            continue
        if rng.randrange(100)<f.chance:
            row[f.label]=field_value(f,row,rng,index,plan)
    if spec.document_type=="Rechnung":
        groups=[("Leistung",spec.labor)]
        if spec.parts:
            groups.append(("Ersatzteil",spec.parts))
        items=[]
        for i in range(rng.randint(len(groups),spec.max_items)):
            group,choices=groups[i] if i<len(groups) else rng.choice(groups)
            qty=rng.randint(1,5) if spec.max_items>1 else 1
            price=Decimal(rng.randint(1500,65000) if spec.max_items>1 else rng.randint(35000,210000))/100
            items.append(dict(category=group,description=rng.choice(choices),quantity=qty,
                              unit=money(price),amount=money(price*qty)))
        net=sum(Decimal(i["amount"]) for i in items)
        vat=money(net*spec.tax_percent/100)
        row.update(items=items,totals=dict(net=money(net),rate=spec.tax_percent,vat=vat,gross=money(net+Decimal(vat))))
    validate(plan,row,index)
    return row


def validate(plan,row,index):
    spec=plan.spec
    def require(ok,label):
        if not ok:
            raise ValueError(f"Die Prüfung ist fehlgeschlagen · {label}")
    require(row["id"]==f"DOC-{index:06d}" and row["version"]==1 and row["spec_id"]==spec.id
            and row["synthetic"] is True,"Dokumentkennung")
    require(row.get("layout")==(spec.layouts[(index-1)%len(spec.layouts)] if spec.layouts else None),"Layout")
    for f in spec.fields:
        key=f.label
        active=not f.condition or row.get(f.condition)==f.equals
        if not active or key not in row:
            require(key not in row and (not active or f.chance<100),key)
            continue
        v=row[key]
        require(type(v) is (int if f.kind=="Ganzzahl" else str) and v!="",key)
        if f.kind=="Auswahl":
            require(v in f.choices,key)
        elif f.kind=="Datum":
            require(plan.start<=date.fromisoformat(v)<=plan.end,key)
        elif f.kind=="Fällig am":
            require(f.low<=(date.fromisoformat(v)-date.fromisoformat(row[f.source])).days<=f.high,key)
        elif f.kind in ("Betrag","Ganzzahl"):
            require(f.low<=Decimal(v)<=f.high,key)
        elif f.kind=="Anteil":
            base=Decimal(row[f.source])
            require(any(money(base*n/100)==v for n in range(f.low,f.high+1)),key)
        elif f.kind in ("Summe","Produkt"):
            a,b=Decimal(row[f.source]),Decimal(row[f.second])
            require(v==money(a+b if f.kind=="Summe" else a*b),key)
        elif f.kind=="Kennung":
            require(v==f"{key[:3].upper()}-{index:06d}",key)
    if spec.document_type=="Rechnung":
        require(1<=len(row["items"])<=spec.max_items,"Positionsanzahl")
        categories={"Leistung":spec.labor}
        if spec.parts:
            categories["Ersatzteil"]=spec.parts
        require(set(i["category"] for i in row["items"])==set(categories),"Positionsarten")
        net=Decimal(0)
        for i in row["items"]:
            require(i["description"] in categories[i["category"]] and type(i["quantity"]) is int
                    and i["quantity"]>0 and Decimal(i["unit"])>0,"Leistung")
            require(money(Decimal(i["unit"])*i["quantity"])==i["amount"],"Positionsbetrag")
            net+=Decimal(i["amount"])
        tax=(net*spec.tax_percent/100).quantize(Decimal(".01"),rounding=ROUND_HALF_UP)
        require(row["totals"]==dict(net=money(net),rate=spec.tax_percent,vat=money(tax),gross=money(net+tax)),
                "Netto, Steuer und Brutto")


def structure(spec,row):
    return (tuple(f.label for f in spec.fields if f.label in row),
            tuple(i["category"] for i in row.get("items",[])))
