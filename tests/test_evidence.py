from invoice_gen.diversity import diversity, outcomes, sample_rows
from invoice_gen.batch_extract import extract
from ui.evidence import DEMO, read, review_rows
from scripts.profile_study import CASES


def test_repetition_is_not_a_file_duplicate():
    rows=[dict(invoice_number=str(i),specialty="X",service_codes_by_visit=v)
          for i,v in enumerate([[["1","650"],["651"]],[["651"],["650"],["650"]],[["652"]]])]
    result=diversity(rows)
    assert (result["ordered"],result["core"],result["singletons"],result["repeated_documents"])==(3,2,1,2)
    assert diversity([{}]) is None
    assert sample_rows(rows,2)==sample_rows(rows,2)


def test_failed_calls_count():
    assert outcomes(read("qwen-batch.json"))==(1,1,3)
    assert outcomes(read("hybrid.json"))==(5,4,1)
    assert outcomes(read("ocr-qwen.json"))==(0,1,0)


def test_hybrid_uses_model_codes():
    row=read("report.json")["invoices"][1]
    def choose(messages,schema):
        assert "reference" not in messages[1]["content"]
        return {"code_column":"B"}
    answer=extract((DEMO/"pairs"/row["files"]["pdf"]).read_bytes(),choose,hybrid=True)
    assert [r["code"] for r in answer["line_items"]]==["1"]*3


def test_trial_and_review():
    rows=read("report.json")["invoices"]
    review=review_rows(rows)
    assert len(review)==48 and sum(r["Anzahl"] for r in review)==10
    assert all(r["Fachprüfung"]=="Offen" for r in review)
    data=read("profiles.json")
    assert len(CASES)==data["tests"]["control"]["n"]==12
    for run in data["training"]:
        assert len(set(run["ids"]))==400 and len(run["profiles"])==(48 if run["wide"] else 9)
        assert not set(run["ids"])&set(data["tests"]["timeline"]["ids"])


def test_mutations_without_hash_mismatch():
    from scripts.audit_challenge import challenge
    result=challenge(DEMO)
    for k,v in result["errors"].items():
        assert v==(0 if k=="Original" else 10)


def test_ocr_and_columns():
    results=read("ocr.json")["results"]
    assert len(results)==18 and len({r["id"] for r in results})==6
    assert any(not r["number"] for r in results)
    assert outcomes(read("columns.json"))==(10,0,0)


def test_statistics_screens():
    from streamlit.testing.v1 import AppTest
    app=AppTest.from_file(str(DEMO.parents[1]/"app.py"),default_timeout=45).run()
    app.get("segmented_control")[0].set_value("Qualität & Evaluation").run()
    app.get("segmented_control")[1].set_value("Datenvielfalt").run()
    assert app.metric[0].label=="Leistungssets" and not app.exception
    app.get("segmented_control")[1].set_value("Modellevaluation").run()
    app.selectbox[1].select("Gespeichertes Beispiel").run()
    app.radio[0].set_value("OCR + Qwen · 1 Scan").run()
    assert app.metric[0].value=="0 / 1" and not app.exception and not app.error
    app.selectbox[1].select("Trainingsexperiment").run()
    assert not app.exception and not app.error
