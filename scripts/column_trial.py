"""Paired digital test with one model call per distinct column prompt."""
import json
from pathlib import Path
from invoice_gen import batch_extract,benchmark
from invoice_gen.diversity import sample_rows,outcomes


def main(folder):
    rows=sample_rows(json.loads((folder/"report.json").read_bytes())["invoices"],100,143)
    provider=benchmark._ollama_training_planner("qwen2.5:3b")[0]
    cache={}
    def cached(messages,schema):
        key=messages[-1]["content"]
        if key not in cache:
            cache[key]=provider(messages,schema)
            cached.calls=provider.calls
        return cache[key]
    cached.calls=0
    data={}
    for name,model in [("rules",None),("hybrid",cached)]:
        attempts=[batch_extract.step(folder,r,Path("output/column-test")/name/f"{i}.json",model,hybrid=bool(model))
                  for i,r in enumerate(rows)]
        score=batch_extract.score(folder,rows,attempts)
        data[name]={k:v for k,v in score.items() if k not in ("groups","details")}
        data[name]["outcomes"]=outcomes(score)
        data[name]["errors"]=[d["id"] for d in score["details"] if not d["correct"]]
        data[name]["failed_ids"]=[a["id"] for a in attempts if "failure" in a]
        print(name,data[name]["outcomes"],score["seconds"])
    data.update(seed=143,model="qwen2.5:3b",ids=[r["invoice_number"] for r in rows],cache=cache)
    Path("examples/university/column-test.json").write_text(json.dumps(data,indent=2))


if __name__=="__main__":
    import sys
    main(Path(sys.argv[1]))
