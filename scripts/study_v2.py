"""Controlled digital text classification, separate from line evaluation."""
import hashlib
import json
import re
import warnings
from collections import Counter
from pathlib import Path
from random import Random
from statistics import mean,stdev
from tempfile import TemporaryDirectory
from zipfile import ZipFile

ROOT=Path(__file__).resolve().parents[1]


def split(rows,setting):
    if setting=="B":
        test=[r for r in rows if r[3]=="statement"]
        pool=[r for r in rows if r[3]!="statement"]
    else:
        test=Random(143).sample(rows,len(rows)//4)
        pool=rows
    groups={r[2] for r in test}
    ids={r[5] for r in test}
    texts={r[0] for r in test}
    train=[r for r in pool if r[2] not in groups and r[5] not in ids and r[0] not in texts]
    if setting=="A" and not {r[3] for r in test}<={r[3] for r in train}:
        raise ValueError("Keine Layoutüberdeckung.")
    return train,test


def main():
    from scripts.evaluate_extraction import load_examples,score,np,OneVsRestClassifier,LogisticRegression,TfidfVectorizer,MultiLabelBinarizer,f1_score,version
    source=ROOT/"examples/extraction-study/dataset.zip"
    with TemporaryDirectory() as tmp, ZipFile(source) as z:
        folder=Path(tmp)
        (folder/"pairs").mkdir()
        manifest=z.read("manifest.jsonl")
        (folder/"manifest.jsonl").write_bytes(manifest)
        meta={}
        for line in manifest.splitlines():
            item=json.loads(line)
            ident=item["invoice_number"]
            if ident in meta or not re.fullmatch(r"RE-[A-Z0-9-]+",ident):
                raise ValueError(ident)
            meta[ident]=item
            for kind,name in item["files"].items():
                if kind not in ("pdf","json") or name!=ident+"."+kind:
                    raise ValueError(name)
                (folder/"pairs"/name).write_bytes(z.read("pairs/"+name))
        rows=load_examples(folder)
    classes=sorted({s["code"] for s in json.loads((ROOT/"data/service_catalog.json").read_bytes())["services"]})
    encoder=MultiLabelBinarizer(classes=classes).fit([[]])
    result=dict(manifest=hashlib.sha256(manifest).hexdigest(),external=None,
                versions={k:version(k) for k in ("numpy","scikit-learn","pypdf")})
    for setting in ("A","B"):
        train,test=split(rows,setting)
        simple=[r for r in train if not r[4]]
        n=min(240,len(simple))
        y=encoder.transform([r[1] for r in test])
        mask=np.array([r[4] for r in test])
        def measure(pred):
            metrics=score(y,pred,mask)
            active=np.where(y.sum(axis=0)>0)[0]
            metrics["macro_f1"]=float(f1_score(y[:,active],pred[:,active],average="macro",zero_division=0))
            for key,labels in [("specialty",[meta[r[5]]["specialty"] for r in test]),("layout",[r[3] for r in test])]:
                metrics[key]={}
                for label in sorted(set(labels)):
                    sub=np.array(labels)==label
                    metrics[key][label]=dict(n=int(sub.sum()),micro_f1=float(f1_score(y[sub],pred[sub],average="micro",zero_division=0)))
            return metrics
        baseline=measure(encoder.transform([set(re.findall(r"(?<!\w)\d+(?!\w)",r[0])) & set(classes) for r in test]))
        runs=[]
        for seed in (11,23,47):
            small=Random(seed).sample(simple,24)
            for name,dataset in [("Klein",small),("Einfach",small+Random(seed).sample([r for r in simple if r not in small],n-24)),
                                 ("Gemischt",small+Random(seed).sample([r for r in train if r not in small],n-24))]:
                vec=TfidfVectorizer(token_pattern=r"(?u)\b\w+\b",sublinear_tf=True)
                x=vec.fit_transform([r[0] for r in dataset])
                model=OneVsRestClassifier(LogisticRegression(C=8,class_weight="balanced",max_iter=500,random_state=seed))
                with warnings.catch_warnings():
                    warnings.filterwarnings("ignore",category=UserWarning,module="sklearn.multiclass")
                    model.fit(x,encoder.transform([r[1] for r in dataset]))
                pred=model.predict(vec.transform([r[0] for r in test]))
                runs.append(dict(method=name,seed=seed,ids=[r[5] for r in dataset],
                    groups=len({r[2] for r in dataset}),surgical=sum(r[4] for r in dataset),**measure(pred)))
        summary=[]
        for name in ("Klein","Einfach","Gemischt","Katalog"):
            arm=[r for r in runs if r["method"]==name] or [baseline]
            row=dict(method=name,n=len(arm[0].get("ids",[])))
            for key in ("micro_f1","macro_f1","exact_code_set","surgical_micro_f1"):
                values=[r[key] for r in arm if r[key]!=None]
                row[key]=round(mean(values),4) if values else None
                row[key+"_sd"]=round(stdev(values),4) if len(values)>1 else None
            summary.append(row)
        result[setting]=dict(test=[r[5] for r in test],complex=int(mask.sum()),runs=runs,baseline=baseline,summary=summary)
        print(setting,len(test),[(s["method"],s["n"],s["micro_f1"],s["micro_f1_sd"]) for s in summary])
    (ROOT/"examples/extraction-study/study-v2.json").write_text(json.dumps(result,indent=2),encoding="utf-8")


if __name__=="__main__":
    main()
