import pytest

from backend.app.ai.triage_facts import ground_facts
from backend.app.ai.triage_models import Observations


@pytest.mark.parametrize("code,label", [
    ("can_speak_full_sentences", "Может говорить целыми фразами"),
    ("regained_consciousness", "Сознание восстановилось"),
    ("head_impact", "Удар головой"),
])
def test_labelled_optional_observation(code, label):
    for answer, expected in (("да", True), ("нет", False)):
        quote = f"{label}: {answer}"
        assert ground_facts(quote + ".")[code] == [expected]
        assert ground_facts(f"{label} {answer}.")[code] == [expected]
        parsed = Observations.model_validate({"symptoms": [{"turn": 1, "quote": quote,
            "code": code, "value": expected}], "numbers": [], "pressures": []})
        assert parsed.items[0].value is expected
    assert ground_facts(f"{label}: да. {label}: нет.")[code] == [True, False]
    for ambiguous in (f"{label}?", f"{label}: да?", f"Возможно {label}: да.", f"{label}: не знаю."):
        assert code not in ground_facts(ambiguous)
