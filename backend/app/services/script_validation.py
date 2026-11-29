
import hashlib
import json
from dataclasses import dataclass
from typing import TYPE_CHECKING

from backend.app.schemas.facts import FACT_FIELDS
from backend.app.schemas.models import (
    Fact,
    Question,
    ScenarioScript,
    ScriptStep,
    TriageInput,
    TriageOutput,
)

if TYPE_CHECKING:
    from backend.app.ai.triage import Scenario, ScenarioCorpus


@dataclass
class ValidatedScript:
    script: ScenarioScript
    questions: list[Question]


def scenario_version(
    protocol_version: str,
    scenario: "Scenario",
) -> str:

    payload = {
        "protocol_version": protocol_version,
        "scenario": scenario.model_dump(mode="json"),
    }

    serialized = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )

    return hashlib.sha256(
        serialized.encode("utf-8")
    ).hexdigest()


def question_status(
    fact: Fact | None,
) -> str:

    if fact is None or fact.status == "unknown":
        return "unanswered"

    if fact.status == "conflict":
        return "needs_review"

    return "answered"


def validate_script(
    data: TriageInput,
    output: TriageOutput,
    facts: list[Fact],
    corpus: "ScenarioCorpus",
    allowed_scenario_ids: frozenset[str],
) -> ValidatedScript:

    if (
        output.call_id != data.call_id
        or output.based_on_input_revision != data.input_revision
        or output.based_on_transcript_revision
        != data.transcript_revision
    ):
        raise ValueError("Analysis identity mismatch")

    if corpus.protocol_version != data.protocol_version:
        raise ValueError("Protocol version mismatch")

    if output.suggestion.status == "unavailable":
        return ValidatedScript(
            script=ScenarioScript(),
            questions=[],
        )

    if output.scenario_id is None:

        if output.questions or output.script_steps:
            raise ValueError(
                "Questions require a versioned scenario"
            )

        return ValidatedScript(
            script=ScenarioScript(),
            questions=[],
        )

    if output.scenario_id not in allowed_scenario_ids:
        raise ValueError(
            "Scenario is not allowed for demonstration"
        )

    scenario = next(
        (
            item
            for item in corpus.scenarios
            if item.id == output.scenario_id
        ),
        None,
    )

    if scenario is None:
        raise ValueError("Unknown scenario")

    expected_version = scenario_version(
        corpus.protocol_version,
        scenario,
    )

    if output.scenario_version != expected_version:
        raise ValueError("Scenario version mismatch")

    effective_facts = {
        fact.code: fact
        for fact in facts
    }

    effective_facts.update({
        fact.code: fact
        for fact in data.manual_facts
        if fact.source == "dispatcher"
    })

    primary_fact = effective_facts.get(
        scenario.primary_fact_code
    )

    if (
        primary_fact is None
        or primary_fact.status != "known"
        or primary_fact.value is not True
    ):
        raise ValueError("Scenario is not applicable")

    allowed_questions = {
        step.id: step
        for step in scenario.steps
    }

    ordered_ids = [
        step.id
        for step in output.script_steps
    ]

    if len(ordered_ids) != len(set(ordered_ids)):
        raise ValueError("Duplicate script step")

    if set(ordered_ids) != set(allowed_questions):
        raise ValueError(
            "Script contains unknown or missing questions"
        )

    questions = []
    script_steps = []

    for order, question_id in enumerate(
        ordered_ids,
        start=1,
    ):
        template = allowed_questions[question_id]

        if template.fact_code not in FACT_FIELDS:
            raise ValueError(
                "Unknown question fact code"
            )

        status = question_status(
            effective_facts.get(template.fact_code)
        )

        questions.append(
            Question(
                id=template.id,
                text=template.text,
                fact_code=template.fact_code,
                status=status,
            )
        )

        script_steps.append(
            ScriptStep(
                id=template.id,
                order=order,
                kind="question",
                text=template.text,
                status=(
                    "completed"
                    if status == "answered"
                    else "pending"
                ),
            )
        )

    return ValidatedScript(
        script=ScenarioScript(
            scenario_id=scenario.id,
            scenario_version=expected_version,
            script_steps=script_steps,
        ),
        questions=questions,
    )
