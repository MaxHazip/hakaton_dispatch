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


def test_extraction_messages_contain_balanced_examples_and_actual_input_last():
    from uuid import uuid4
    from backend.app.ai.triage_models import extraction_messages
    from backend.app.schemas.models import TranscriptSegment

    messages = extraction_messages([
        TranscriptSegment(id=uuid4(), speaker="caller", text="Мне 30 лет.", start_ms=0, end_ms=1000),
    ])
    assert messages[0]["role"] == "system"
    assert messages[-1] == {"role": "user", "content": "1. Мне 30 лет."}
    examples = [Observations.model_validate_json(msg["content"], strict=True)
                for msg in messages if msg["role"] == "assistant"]
    assert any(item.code == "age" for ex in examples for item in ex.numbers)
    assert any(not item.value for ex in examples for item in ex.symptoms)
    assert any(ex.pressures for ex in examples)
    assert any(not ex.items for ex in examples)
    assert not any(item.code == "age" and item.value == 30 for ex in examples for item in ex.numbers)


@pytest.mark.parametrize("text,quote,expected", [
    ("Мне 30 лет.", "мне 30 лет", "Мне 30 лет"),
    ("Мне 30 лет.", "30 лет", "30 лет"),
    ("Мне 30 лет.", "Мне 31 год", None),
    ("Мне 30 лет.", "Мне 30 лет!", None),
    ("Мне 30 лет.", "   ", None),
    ("Мне 30 лет. МНЕ 30 ЛЕТ.", "мне 30 лет", None),
])
def test_literal_quote_restores_only_case(text, quote, expected):
    from backend.app.ai.triage_models import literal_quote

    assert literal_quote(text, quote) == expected


def test_ollama_restores_source_quote_without_changing_fact(ollama):
    from uuid import uuid4
    from backend.app.schemas.models import TranscriptSegment

    _, connection = ollama
    response = connection.getresponse.return_value.__enter__.return_value
    response.read.return_value = json.dumps({"message": {"content": json.dumps({
        "symptoms": [], "numbers": [
            {"turn": 1, "quote": "мне 30 лет", "code": "age", "value": 30},
            {"turn": 1, "quote": "Мне 31 год", "code": "age", "value": 31},
        ], "pressures": [],
    })}}).encode()
    turns = [TranscriptSegment(id=uuid4(), speaker="caller", text="Мне 30 лет.", start_ms=0, end_ms=1000)]
    result = LocalOllama("http://127.0.0.1:11434").extract(turns)
    assert result.numbers[0].quote == "Мне 30 лет"
    assert result.numbers[0].value == 30
    # A nonmatching quote remains unverified; the grounding boundary rejects it.
    assert result.numbers[1].quote == "Мне 31 год"
    assert result.numbers[1].quote not in turns[0].text
