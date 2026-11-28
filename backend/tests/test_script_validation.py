
from uuid import uuid4

import pytest

from backend.app.ai.triage import ScenarioCorpus
from backend.app.schemas.models import (
    Fact,
    ScriptStep,
    TranscriptSegment,
    TriageInput,
    TriageOutput,
    TriageSuggestion,
)
from backend.app.services.script_validation import (
    scenario_version,
    validate_script,
)


@pytest.fixture
def corpus():
    return ScenarioCorpus.model_validate({
        "protocol_version": "demo-data-entry-v1",
        "review_status": "draft",
        "scenarios": [
            {
                "id": "dizziness",
                "title": "Учебный шаблон",
                "retrieval_text": "Головокружение",
                "primary_fact_code": "dizziness",
                "steps": [
                    {
                        "id": "q_age",
                        "kind": "question",
                        "fact_code": "age",
                        "text": "Сколько вам лет?",
                    },
                    {
                        "id": "q_onset",
                        "kind": "question",
                        "fact_code": "onset_minutes",
                        "text": "Когда это началось?",
                    },
                ],
            },
        ],
    })


@pytest.fixture
def analysis_data(corpus):

    segment_id = uuid4()

    data = TriageInput(
        call_id=uuid4(),
        transcript_revision=1,
        input_revision=1,
        protocol_version="demo-data-entry-v1",
        transcript=[
            TranscriptSegment(
                id=segment_id,
                speaker="caller",
                text="Мне 30 лет, кружится голова",
                start_ms=0,
                end_ms=1000,
            ),
        ],
        manual_facts=[],
    )

    facts = [
        Fact(
            code="age",
            status="known",
            source="ai",
            value=30,
            unit="years",
            evidence_segment_ids=[segment_id],
        ),
        Fact(
            code="dizziness",
            status="known",
            source="ai",
            value=True,
            evidence_segment_ids=[segment_id],
        ),
    ]

    output = TriageOutput(
        call_id=data.call_id,
        based_on_transcript_revision=1,
        based_on_input_revision=1,
        scenario_id="dizziness",
        scenario_version=scenario_version(
            corpus.protocol_version,
            corpus.scenarios[0],
        ),
        facts=facts,
        questions=[],
        script_steps=[
            ScriptStep(
                id="q_onset",
                order=1,
                kind="question",
                text="Когда это началось?",
                status="pending",
            ),
            ScriptStep(
                id="q_age",
                order=2,
                kind="question",
                text="Сколько вам лет?",
                status="pending",
            ),
        ],
        suggestion=TriageSuggestion(
            status="insufficient_data",
            priority=None,
        ),
    )

    return data, output, facts


ALLOWED = frozenset({"dizziness"})


def test_preserves_ai_question_order(
    corpus,
    analysis_data,
):
    data, output, facts = analysis_data

    result = validate_script(
        data, output, facts, corpus, ALLOWED
    )

    assert [
        step.id
        for step in result.script.script_steps
    ] == ["q_onset", "q_age"]


def test_calculates_step_status(
    corpus,
    analysis_data,
):
    data, output, facts = analysis_data

    result = validate_script(
        data, output, facts, corpus, ALLOWED
    )

    assert (
        result.script.script_steps[0].status
        == "pending"
    )

    assert (
        result.script.script_steps[1].status
        == "completed"
    )


def test_uses_catalog_text(
    corpus,
    analysis_data,
):
    data, output, facts = analysis_data

    output.script_steps[0].text = "Изменённый текст"

    result = validate_script(
        data, output, facts, corpus, ALLOWED
    )

    assert (
        result.script.script_steps[0].text
        == "Когда это началось?"
    )


def test_manual_fact_has_priority(
    corpus,
    analysis_data,
):
    data, output, facts = analysis_data

    data.manual_facts.append(
        Fact(
            code="age",
            status="unknown",
            source="dispatcher",
            value=None,
            unit="years",
        )
    )

    result = validate_script(
        data, output, facts, corpus, ALLOWED
    )

    assert (
        result.script.script_steps[1].status
        == "pending"
    )


def test_rejects_unknown_question(
    corpus,
    analysis_data,
):
    data, output, facts = analysis_data

    output.script_steps[0].id = "q_unknown"

    with pytest.raises(ValueError):
        validate_script(
            data, output, facts, corpus, ALLOWED
        )


def test_rejects_missing_question(
    corpus,
    analysis_data,
):
    data, output, facts = analysis_data

    output.script_steps.pop()

    with pytest.raises(ValueError):
        validate_script(
            data, output, facts, corpus, ALLOWED
        )


def test_rejects_duplicate_question(
    corpus,
    analysis_data,
):
    data, output, facts = analysis_data

    output.script_steps[0].id = "q_age"

    with pytest.raises(ValueError):
        validate_script(
            data, output, facts, corpus, ALLOWED
        )


def test_rejects_wrong_version(
    corpus,
    analysis_data,
):
    data, output, facts = analysis_data

    output.scenario_version = "incorrect"

    with pytest.raises(ValueError):
        validate_script(
            data, output, facts, corpus, ALLOWED
        )


def test_rejects_unapproved_demo_scenario(
    corpus,
    analysis_data,
):
    data, output, facts = analysis_data

    with pytest.raises(ValueError):
        validate_script(
            data,
            output,
            facts,
            corpus,
            frozenset(),
        )


def test_rejects_stale_revision(
    corpus,
    analysis_data,
):
    data, output, facts = analysis_data

    output.based_on_input_revision = 0

    with pytest.raises(ValueError):
        validate_script(
            data, output, facts, corpus, ALLOWED
        )


def test_rejects_inapplicable_scenario(
    corpus,
    analysis_data,
):
    data, output, facts = analysis_data

    data.manual_facts.append(
        Fact(
            code="dizziness",
            status="known",
            value=False,
            source="dispatcher",
        )
    )

    with pytest.raises(ValueError):
        validate_script(
            data, output, facts, corpus, ALLOWED
        )
