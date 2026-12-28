import json
from pathlib import Path
from random import Random
from collections import Counter

from streamlit.testing.v1 import AppTest

from invoice_gen import training_plan
from invoice_gen.training import _balanced_structures
from invoice_gen.training_plan import TrainingPlan


def test_unequal_pools_receive_equal_specialty_counts():
    plan = TrainingPlan(pools=[
        {"specialty": name, "consultation": False, "visits": [{"codes": codes}]}
        for name, codes in [("A", ["1"]), ("B", ["2", "3", "4", "5"])]
    ])
    examples = list(_balanced_structures(plan, Random(42), 9))
    assert sorted(Counter(name for name, _, _ in examples).values()) == [4, 5]
    assert len(set(examples)) == 5


def test_gemini_request_uses_session_key(monkeypatch):
    def respond(request, provider):
        assert provider == "Gemini"
        assert request.get_header("X-goog-api-key") == "test-key"
        assert "responseJsonSchema" in json.loads(request.data)["generationConfig"]
        return {"candidates": [{"content": {"parts": [{"text": '{"pools":[]}'}]}}]}
    monkeypatch.setattr(training_plan, "_request_json", respond)
    select, _ = training_plan.gemini_training_planner("test-key")
    assert select([{"content": "system"}, {"content": "user"}], TrainingPlan) == {"pools": []}


def test_demo_entrypoint_and_results(tmp_path, monkeypatch):
    from invoice_gen import training
    original = training.run_training_dataset
    def run(**kwargs):
        kwargs["output_root"] = tmp_path
        return original(**kwargs)
    monkeypatch.setattr(training, "run_training_dataset", run)
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=45).run()
    next(b for b in app.button if b.label=="Neuen Datensatz erstellen").click().run()
    assert app.get("segmented_control")[0].value == "Datensatz erstellen"
    def click(label):
        next(b for b in app.button if b.label==label).click().run()
        assert not app.exception and not app.error
    click("Generierungsplan erstellen")
    assert not list(tmp_path.glob("training-*"))
    app.number_input[0].set_value(25).run()
    assert "proposal" not in app.session_state
    app.number_input[0].set_value(24).run()
    click("Generierungsplan erstellen")
    click("Datensatz generieren")
    app.run()
    assert len(list(tmp_path.glob("training-*")))==1
    click("Ergebnisse analysieren")
    assert app.metric[0].value=="24"
    assert app.metric[1].value=="24"
    assert app.metric[2].label=="Validierungsfehler" and app.metric[2].value=="0"
    assert app.metric[3].label=="Rechnungsstrukturen"
