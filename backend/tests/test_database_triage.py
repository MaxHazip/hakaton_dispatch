"""Synthetic tests of the live lookup wrapper, independent of Ollama and PostgreSQL."""
import asyncio
from pathlib import Path
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from backend.app.ai.triage import LocalTriage, ScenarioCorpus
from backend.app.ai.triage_models import Observations
from backend.app.schemas.models import Fact, TranscriptSegment, TriageInput
from backend.app.services.database_triage import DatabaseTriage
from backend.app.services.script_validation import scenario_version, validate_script

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("mode", ["success", "missing", "failure", "manual_denial"])
def test_catalogue_lookup(mode):
    corpus = ScenarioCorpus.model_validate_json((ROOT / "demo/scenarios/rag-corpus.v1.json").read_bytes())
    data = TriageInput(call_id=uuid4(), transcript_revision=1, input_revision=1,
        protocol_version=corpus.protocol_version, transcript=[TranscriptSegment(id=uuid4(),
        speaker="caller", text="Мне 30 лет. Кружится голова.", start_ms=0, end_ms=1000)], manual_facts=[])
    if mode == "manual_denial":
        data.manual_facts = [Fact(code="dizziness", status="known", value=False, source="dispatcher")]
    local = LocalTriage(corpus, lambda _: (1., 0.),
        lambda _: Observations(symptoms=[], numbers=[], pressures=[]), extract_only=True)
    search = AsyncMock(return_value=list(reversed(corpus.scenarios)) if mode == "success" else [])
    if mode == "failure":
        search.side_effect = RuntimeError("test")
    output = asyncio.run(DatabaseTriage(local, corpus, search).analyze(data))
    assert any(f.code == "age" and f.value == 30 for f in output.facts)
    assert output.suggestion.priority is None
    if mode == "success":
        assert output.scenario_id == "dizziness"
        assert output.scenario_version == scenario_version(corpus.protocol_version, corpus.scenarios[0])
        assert output.questions[-1].fact_code == "age"
        assert output.questions[-1].status == "answered"
        script = validate_script(data, output, output.facts, corpus, frozenset({"dizziness"}))
        assert script.questions == output.questions
    else:
        assert output.scenario_id is None and not output.questions
    if mode == "manual_denial":
        search.assert_not_awaited()
    else:
        search.assert_awaited_once()


@pytest.mark.parametrize("complaint,scenario_id,optional_code", [
    ("Мне трудно дышать.", "breathing_complaint", "can_speak_full_sentences"),
    ("Я потерял сознание.", "consciousness_loss_report", "regained_consciousness"),
])
def test_archive_derived_questions(complaint, scenario_id, optional_code):
    corpus = ScenarioCorpus.model_validate_json((ROOT / "demo/scenarios/rag-corpus.v1.json").read_bytes())
    data = TriageInput(call_id=uuid4(), transcript_revision=1, input_revision=1,
        protocol_version=corpus.protocol_version, transcript=[TranscriptSegment(id=uuid4(),
        speaker="caller", text=complaint, start_ms=0, end_ms=1000)], manual_facts=[])
    local = LocalTriage(corpus, lambda _: (1., 0.),
        lambda _: Observations(symptoms=[], numbers=[], pressures=[]), extract_only=True)
    search = AsyncMock(return_value=corpus.scenarios)
    port = DatabaseTriage(local, corpus, search)
    output = asyncio.run(port.analyze(data))
    assert output.scenario_id == scenario_id
    assert output.suggestion.priority is None
    assert next(q for q in output.questions if q.fact_code == optional_code).status == "unanswered"
    assert not any(f.code == optional_code for f in output.facts)
    assert validate_script(data, output, output.facts, corpus, frozenset({scenario_id})).questions == output.questions
    data.manual_facts = [Fact(code=optional_code, status="known", value=False, source="dispatcher")]
    corrected = asyncio.run(port.analyze(data))
    assert next(q for q in corrected.questions if q.fact_code == optional_code).status == "answered"
    assert corrected.suggestion.priority is None
