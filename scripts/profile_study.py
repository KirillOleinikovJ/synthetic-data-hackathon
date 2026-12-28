"""Cross-layout and cross-renderer diagnostic code classification."""
import json
import re
from collections import Counter
from pathlib import Path
from random import Random
from statistics import mean, stdev
from io import BytesIO

ROOT = Path(__file__).resolve().parents[1]
# Manually composed transcription challenges. No tariffs or clinical claims.
CASES = [
    ["650", "651"], ["1", "652", "652"], ["653", "650", "652"],
    ["602", "605"], ["1", "610", "607"], ["608", "608", "603"],
    ["1401", "1413"], ["1", "1400", "1407"], ["1409", "1412", "1412"],
    ["1201", "1202"], ["1", "1227", "1244"], ["1241", "1241", "1234"],
]


def controls(folder):
    from reportlab.pdfgen.canvas import Canvas
    from pypdf import PdfReader
    folder.mkdir(exist_ok=True, parents=True)
    rows=[]
    for i,codes in enumerate(CASES):
        buf=BytesIO()
        pdf=Canvas(buf,pagesize=(540,420),invariant=True)
        pdf.setFillColorRGB(.09,.22,.33)
        pdf.rect(0,346,540,74,fill=1,stroke=0)
        pdf.setFillColorRGB(1,1,1)
        pdf.setFont("Helvetica-Bold",17)
        pdf.drawString(28,374,"Leistungsnachweis   /   Musterpraxis")
        pdf.setFillColorRGB(.1,.22,.32)
        pdf.setFont("Helvetica",12)
        pdf.drawString(28,310,f"Testbeleg K-{i+101}     |     Quartal 2     |     Stand 2025")
        for j,c in enumerate(codes):
            y=258-j*56
            pdf.setStrokeColorRGB(.68,.77,.8)
            pdf.line(28,y-15,510,y-15)
            date=f"{12+j}.06.2025"
            text=[f"{date}      Untersuchung     GOÄ {c}     Anzahl 1",
                  f"Nr. {c}     Termin {date}      Fachdiagnostik",
                  f"Leistung am {date}     Tarifziffer [{c}]     1 Stück"][i%3]
            pdf.drawString(28,y,text)
        pdf.setFont("Helvetica-Oblique",10)
        pdf.drawString(28,38,"Synthetischer Auszug zur Texterkennung. Keine Rechnung.")
        pdf.save()
        ident=f"K-{i+101}"
        (folder/f"{ident}.pdf").write_bytes(buf.getvalue())
        text=PdfReader(BytesIO(buf.getvalue())).pages[0].extract_text()
        rows.append((text,sorted(set(codes)),tuple(sorted(codes)),"control",False,ident))
    return rows


def sample(pool,meta,seed,wide):
    rng=Random(seed)
    selected=[]
    for area in sorted({meta[r[5]]["specialty"] for r in pool}):
        rows=[r for r in pool if meta[r[5]]["specialty"]==area]
        rng.shuffle(rows)
        groups={}
        for r in rows:
            groups.setdefault(meta[r[5]]["indication"],[]).append(r)
        if wide:
            part=[v.pop() for v in groups.values()]
            part+=rng.sample([r for v in groups.values() for r in v],100-len(part))
        else:
            part=sorted(rows,key=lambda r:-len(groups[meta[r[5]]["indication"]]))[:100]
        assert len(part)==100
        selected.extend(part)
    return selected


def main(folder):
    from scripts.evaluate_extraction import load_examples, np, OneVsRestClassifier, LogisticRegression, TfidfVectorizer, MultiLabelBinarizer, f1_score
    rows=load_examples(folder)
    if len(rows)!=3000:
        raise ValueError('Bitte den 3000er-Demolauf verwenden.')
    meta={r["invoice_number"]:r for r in json.loads((folder/"report.json").read_bytes())["invoices"]}
    tests={"timeline":[r for r in rows if r[3]=="timeline"],"control":controls(ROOT/"output/controls")}
    banned={r[2] for group in tests.values() for r in group}
    texts={r[0] for group in tests.values() for r in group}
    pool=[r for r in rows if r[2] not in banned and r[0] not in texts and r[3]!="timeline"]
    labels=sorted({r["code"] for r in json.loads((ROOT/"data/service_catalog.json").read_bytes())["services"]})
    enc=MultiLabelBinarizer(classes=labels).fit([[]])
    result={"training":[], "tests":{}}
    def measure(test,pred):
        y=enc.transform([r[1] for r in test])
        return dict(f1=float(f1_score(y,pred,average="micro",zero_division=0)),
                    exact=float(np.all(y==pred,axis=1).mean()))
    for name,test in tests.items():
        pred=enc.transform([set(re.findall(r"(?<!\w)\d+(?!\w)",r[0])) & set(labels) for r in test])
        result["tests"][name]=dict(n=len(test),ids=[r[5] for r in test],catalog=measure(test,pred))
    for seed in [11,23,47]:
        for wide in [False,True]:
            train=sample(pool,meta,seed,wide)
            profiles=Counter(meta[r[5]]["indication"] for r in train)
            assert not {r[2] for r in train}&banned
            if wide:
                assert len(profiles)==48
            v=TfidfVectorizer(token_pattern=r"(?u)\b\w+\b",sublinear_tf=True)
            x=v.fit_transform([r[0] for r in train])
            model=OneVsRestClassifier(LogisticRegression(C=8,class_weight="balanced",max_iter=500,random_state=seed))
            model.fit(x,enc.transform([r[1] for r in train]))
            run=dict(seed=seed,wide=wide,profiles=profiles,ids=[r[5] for r in train])
            for name,test in tests.items():
                run[name]=measure(test,model.predict(v.transform([r[0] for r in test])))
            result["training"].append(run)
    for name,test in result["tests"].items():
        for wide in [False,True]:
            runs=[r for r in result["training"] if r["wide"]==wide]
            f=[r[name]["f1"] for r in runs]
            test["wide" if wide else "narrow"]=dict(profiles=len(runs[0]["profiles"]),f1=mean(f),sd=stdev(f),exact=mean(r[name]["exact"] for r in runs))
        print(name,{k:v for k,v in test.items() if k!="ids"})
    (ROOT/"examples/university/profiles.json").write_text(json.dumps(result,indent=2))


if __name__=="__main__":
    import sys
    main(Path(sys.argv[1]))
