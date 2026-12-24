"""Strict ordered line and field matching for generic documents."""
import json
from collections import Counter


def evaluate(folder,plan,payload):
    if not isinstance(payload,list) or len(payload)>10000:
        raise ValueError("Bitte eine Liste von Vorhersagen mit je einer Dokumentkennung hochladen.")
    preds={}
    for p in payload:
        if not isinstance(p,dict) or not isinstance(p.get("id"),str) or p["id"] in preds:
            raise ValueError("Bitte pro Dokument genau eine eindeutige Kennung angeben.")
        if not isinstance(p.get("items",[]),list) or not all(isinstance(x,dict) for x in p.get("items",[])):
            raise ValueError("Bitte die Positionen als Liste von Objekten übergeben.")
        preds[p["id"]]=p
    if preds.keys()-{f"DOC-{i:06d}" for i in range(1,plan.count+1)}:
        raise ValueError("Die Vorhersagen enthalten unbekannte Dokumentkennungen.")
    counts=Counter()
    examples=[]
    fields=Counter()
    hits=Counter()
    for i in range(1,plan.count+1):
        key=f"DOC-{i:06d}"
        ref=json.loads((folder/"pairs"/(key+".json")).read_bytes())
        pred=preds.get(key,{})
        complete=bool(pred)
        def compare(a,b,title):
            nonlocal complete
            exact=True
            for field in sorted(a.keys()|b.keys()):
                label=title+field
                fields[label]+=1
                counts["expected"]+=int(field in a)
                counts["predicted"]+=int(field in b)
                if field in a and field in b and type(a[field])==type(b[field]) and a[field]==b[field]:
                    hits[label]+=1
                    counts["hits"]+=1
                else:
                    complete=exact=False
                    if len(examples)<100:
                        examples.append({"Dokument":key,"Feld":label,"Befund":"Fehlt" if field not in b else
                                         "Zusätzlich" if field not in a else "Abweichung"})
            return exact
        ignore={"synthetic","id","spec_id","version","layout","items","totals"}
        compare({k:v for k,v in ref.items() if k not in ignore},{k:v for k,v in pred.items() if k not in ignore},"")
        if not isinstance(pred.get("totals",{}),dict):
            raise ValueError("Bitte die Summen als Objekt übergeben.")
        compare(ref.get("totals",{}),pred.get("totals",{}),"Summen · ")
        a,b=ref.get("items",[]),pred.get("items",[])
        for j in range(max(len(a),len(b))):
            exact=compare(a[j] if j<len(a) else {},b[j] if j<len(b) else {},"Position · ")
            status="extra" if j>=len(a) else "missing" if j>=len(b) else "exact" if exact else "wrong"
            counts[status]+=1
            if status!="exact":
                complete=False
        counts["documents"]+=int(complete)
    def ratio(a,b):
        return a/b if b else None
    return dict(precision=ratio(counts["hits"],counts["predicted"]),recall=ratio(counts["hits"],counts["expected"]),
                f1=ratio(2*counts["hits"],counts["predicted"]+counts["expected"]),
                lines=ratio(counts["exact"],sum(counts[k] for k in ("extra","missing","exact","wrong"))),
                documents=counts["documents"]/plan.count,missing=counts["missing"],extra=counts["extra"],
                wrong=counts["wrong"],fields={f:hits[f]/n for f,n in fields.items()},examples=examples)
