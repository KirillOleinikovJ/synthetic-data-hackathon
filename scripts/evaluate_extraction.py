"""Compare PDF-to-code extraction with and without synthetic augmentation."""

import argparse
import hashlib
from io import BytesIO
from importlib.metadata import version
import json
import re
import warnings
from pathlib import Path
from random import Random

import numpy as np
from pypdf import PdfReader
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import f1_score
from sklearn.multiclass import OneVsRestClassifier
from sklearn.preprocessing import MultiLabelBinarizer


def load_examples(folder):
    examples = []
    for row in map(json.loads, (folder / "manifest.jsonl").read_text(encoding="utf-8").splitlines()):
        blobs = {}
        for kind in ("pdf","json"):
            blob = (folder/"pairs"/row["files"][kind]).read_bytes()
            if hashlib.sha256(blob).hexdigest() != row["sha256"][kind]:
                raise ValueError(f"{row['invoice_number']}: {kind} differs from study manifest")
            blobs[kind] = blob
        record = json.loads(blobs["json"])
        codes = sorted({line["code"] for line in record["line_items"]})
        group = tuple(sorted(line["code"] for line in record["line_items"]))
        pdf = PdfReader(BytesIO(blobs["pdf"]))
        text = "\n".join(page.extract_text() for page in pdf.pages)
        examples.append((text, codes, group, row["layout"], bool(record["materials"]), row["invoice_number"]))
    return examples


def score(y, predicted, mask):
    return {"micro_f1": round(float(f1_score(y, predicted, average="micro", zero_division=0)), 4),
            "exact_code_set": round(float(np.mean(np.all(y == predicted, axis=1))), 4),
            "surgical_micro_f1": round(float(f1_score(y[mask], predicted[mask], average="micro",
                                                       zero_division=0)), 4) if mask.any() else None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    print(json.dumps(experiment(args.run,args.output)))


def experiment(run,output):
    from types import SimpleNamespace
    args=SimpleNamespace(run=run,output=output)
    rows = load_examples(args.run)
    patients={r[5]:json.loads((run/"pairs"/(r[5]+".json")).read_bytes())["patient_number"] for r in rows}
    test = [r for r in rows if r[3] == "statement"]
    heldout = {r[2] for r in test}
    people={patients[r[5]] for r in test}
    texts={r[0] for r in test}
    train = [r for r in rows if r[3] != "statement" and r[2] not in heldout
             and patients[r[5]] not in people and r[0] not in texts]
    simple = [r for r in train if not r[4]]
    if len(simple) < 48 or not test:
        raise ValueError("Generate a larger dataset for a disjoint test and training split.")
    catalog = Path(__file__).resolve().parents[1] / "data/service_catalog.json"
    classes = sorted({s["code"] for s in json.loads(catalog.read_bytes())["services"]})
    encoder = MultiLabelBinarizer(classes=classes).fit([[]])
    y = encoder.transform([r[1] for r in test])
    mask = np.array([r[4] for r in test])
    predictions = encoder.transform([set(re.findall(r"(?<!\w)\d+(?!\w)", r[0])) & set(classes) for r in test])
    result = {"task": "Set of billed GOÄ codes per digital PDF, from its embedded text",
              "test_layout": "statement", "test_documents": len(test), "surgical_test_documents": int(mask.sum()),
              "split": "Test layout and full service-code multisets excluded from training",
              "catalog_token_baseline": score(y, predictions, mask), "runs": []}
    batch = json.loads((args.run/"report.json").read_bytes())
    result["dataset"] = {k:batch[k] for k in ("count","seed","period_start","period_end","age_min","age_max",
                                          "catalog_version","balance_specialties","complex_pathway_invoices")}
    result["dataset"]["manifest_sha256"] = hashlib.sha256((args.run/"manifest.jsonl").read_bytes()).hexdigest()
    result["test_ids"] = [row[5] for row in test]
    result["software"] = {name:version(name) for name in ("pypdf","numpy","scikit-learn")}
    result["classifier"] = {"features":"word TF-IDF, sublinear_tf", "estimator":"one-vs-rest logistic regression",
                            "C":8, "class_weight":"balanced","max_iter":500}
    for seed in (11, 23, 47):
        baseline = Random(seed).sample(simple, 24)
        remaining = [row for row in train if row not in baseline]
        augmented = baseline + Random(seed).sample(remaining, min(len(remaining), 216))
        simple_candidates = [r for r in remaining if not r[4]]
        size = min(len(augmented) - len(baseline), len(simple_candidates))
        simple_control = baseline + Random(seed).sample(simple_candidates, size)
        augmented = augmented[:len(simple_control)]
        for name, dataset in [("small", baseline), ("simple_only", simple_control), ("augmented", augmented)]:
            vectorizer = TfidfVectorizer(token_pattern=r"(?u)\b\w+\b", sublinear_tf=True)
            x = vectorizer.fit_transform([r[0] for r in dataset])
            model = OneVsRestClassifier(LogisticRegression(C=8, class_weight="balanced", max_iter=500))
            with warnings.catch_warnings():
                warnings.filterwarnings("ignore", category=UserWarning, module="sklearn.multiclass")
                model.fit(x, encoder.transform([r[1] for r in dataset]))
            predicted = model.predict(vectorizer.transform([r[0] for r in test]))
            result["runs"].append({"seed": seed, "arm": name, "train_documents": len(dataset), "train_ids": [row[5] for row in dataset],
                                   **score(y, predicted, mask)})
    result["means"] = {name: {metric: round(float(np.mean([r[metric] for r in result["runs"]
                         if r["arm"] == name])), 4) for metric in ("micro_f1", "exact_code_set")}
                       for name in ("small", "simple_only", "augmented")}
    args.output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result


if __name__ == "__main__":
    main()
