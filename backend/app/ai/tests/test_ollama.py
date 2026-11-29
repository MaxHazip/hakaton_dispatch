import json
from unittest.mock import MagicMock

import pytest

from backend.app.ai.ports import AIUnavailable
from backend.app.ai.triage_models import LocalOllama, Observations


@pytest.fixture
def ollama(monkeypatch):
    connection = MagicMock()
    response = connection.getresponse.return_value.__enter__.return_value
    response.status = 200
    monkeypatch.setattr("backend.app.ai.triage_models.HTTPConnection", lambda *args, **kwargs: connection)

    def extract(content):
        response.read.return_value = json.dumps({"message": {"content": content}}).encode()
        return LocalOllama("http://127.0.0.1:11434", "qwen2.5:3b-instruct").extract([])

    return extract, connection


def test_ollama_sends_structured_schema_and_preserves_negative_observation(ollama):
    extract, connection = ollama
    negative = {"turn": 1, "quote": "No chest pain", "code": "chest_pain", "value": False}
    pressure = {"turn": 2, "quote": "150/90", "code": "blood_pressure",
                "value": {"systolic": 150, "diastolic": 90}}
    observed = extract(json.dumps({"symptoms": [negative], "numbers": [], "pressures": [pressure]}))
    assert observed.symptoms[0].value is False
    assert observed.symptoms[0].turn == 1
    assert observed.symptoms[0].quote == negative["quote"]
    assert observed.numbers == []
    assert observed.pressures[0].value.model_dump() == pressure["value"]
    method, path, body = connection.request.call_args.args
    request = json.loads(body)
    assert (method, path) == ("POST", "/api/chat")
    assert request["model"] == "qwen2.5:3b-instruct"
    assert request["format"] == Observations.model_json_schema()
    assert request["think"] is False


@pytest.mark.parametrize("field,code,value", [
    ("symptoms", "chest_pain", "Нет"),
    ("symptoms", "chest_pain", None),
    ("numbers", "age", "54"),
    ("numbers", "age", False),
    ("pressures", "blood_pressure", {"systolic": "150", "diastolic": 90}),
    ("pressures", "blood_pressure", {"systolic": 150, "diastolic": True}),
])
def test_ollama_rejects_values_outside_the_schema(ollama, field, code, value):
    extract, _ = ollama
    payload = {"symptoms": [], "numbers": [], "pressures": []}
    payload[field].append({"code": code, "value": value, "quote": "test turn", "turn": 1})
    with pytest.raises(AIUnavailable):
        extract(json.dumps(payload))


def test_ollama_rejects_markdown_wrapping(ollama):
    extract, _ = ollama
    with pytest.raises(AIUnavailable):
        extract('```json\n{"symptoms":[],"numbers":[],"pressures":[]}\n```')

def test_ollama_rejects_truncated_generation(ollama):
    _, connection = ollama

    response = (
        connection.getresponse
        .return_value.__enter__.return_value
    )

    response.read.return_value = json.dumps({
        "done": True,
        "done_reason": "length",
        "message": {
            "content": json.dumps({
                "symptoms": [],
                "numbers": [],
                "pressures": [],
            }),
        },
    }).encode()

    adapter = LocalOllama(
        "http://127.0.0.1:11434",
        "qwen2.5:3b-instruct",
    )

    with pytest.raises(AIUnavailable):
        adapter.extract([])


def test_default_model_matches_demo_configuration():
    assert LocalOllama("http://127.0.0.1:11434").model == "qwen2.5:3b-instruct"
