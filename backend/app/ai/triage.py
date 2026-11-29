"""Local TriagePort implementation for the versioned training corpus."""

import asyncio
import re
from collections.abc import Callable, Iterable, Sequence
from math import fsum, isfinite
from pathlib import Path
from threading import Lock
from typing import Literal
from uuid import UUID

from pydantic import Field, model_validator

from backend.app.ai.ports import AIUnavailable
from backend.app.ai.triage_facts import Value, ground_facts
from backend.app.ai.triage_models import E5Encoder, LocalOllama, Observations, literal_quote
from backend.app.schemas.models import (
    AnalysisStatus, Code, DTO, Fact, FactValue, Priority, Question, Reason, TranscriptSegment,
    TriageInput, TriageOutput, TriageSuggestion,
)


DEFAULT_OLLAMA_TIMEOUT = 5.0
DEFAULT_ANALYSIS_TIMEOUT = 6.0
MIN_ASR_CONFIDENCE = 0.50
UNITS = {"age": "years", "onset_minutes": "minutes", "blood_pressure": "mmHg"}


class QuestionStep(DTO):
    id: Code
    kind: Literal["question"]
    fact_code: Code
    text: str = Field(min_length=1, max_length=500)


class ApprovedRule(DTO):
    priority: Priority
    when: dict[Code, FactValue] = Field(min_length=1)
    reason: Reason


class DraftSource(DTO):
    id: Code
    filename: str = Field(min_length=1, max_length=200)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class Scenario(DTO):
    id: Code
    title: str
    retrieval_text: str = Field(min_length=1)
    primary_fact_code: Literal["dizziness", "chest_pain", "shortness_of_breath", "loss_of_consciousness"]
    draft_source: DraftSource | None = None
    steps: list[QuestionStep] = Field(min_length=1)
    approved_rule: ApprovedRule | None = None

    @model_validator(mode="after")
    def check_primary_condition(self):
        if self.approved_rule is not None and self.approved_rule.when.get(self.primary_fact_code, True) is not True:
            raise ValueError("An approved rule must require an affirmed primary complaint")
        return self


class ScenarioCorpus(DTO):
    protocol_version: str = Field(min_length=1)
    review_status: Literal["draft", "approved"]
    scenarios: list[Scenario] = Field(min_length=1)

    @model_validator(mode="after")
    def check_catalog(self):
        if len({scenario.id for scenario in self.scenarios}) != len(self.scenarios):
            raise ValueError("Duplicate scenario ID")
        steps = [step.id for scenario in self.scenarios for step in scenario.steps]
        if len(steps) != len(set(steps)):
            raise ValueError("Duplicate question ID")
        if self.review_status == "draft" and any(scenario.approved_rule for scenario in self.scenarios):
            raise ValueError("Draft scenarios cannot supply approved rules")
        return self


def _same_value(left: object, right: object) -> bool:
    return type(left) is type(right) and left == right


def _combine_grounded(
    evidence: dict[str, list[tuple[Value, UUID]]], observations: Observations, turns: list[TranscriptSegment],
) -> dict[str, Fact]:
    preferred: dict[str, UUID] = {}
    for observation in observations.items:
        if observation.turn > len(turns):
            continue
        turn = turns[observation.turn - 1]
        quote = literal_quote(turn.text, observation.quote)
        if quote is not None and any(
            key == turn.id and _same_value(value, observation.value)
            for value, key in evidence.get(observation.code, [])
        ):
            preferred.setdefault(observation.code, turn.id)

    facts = {}
    for code, entries in evidence.items():
        value = entries[0][0]
        conflict = any(not _same_value(value, candidate) for candidate, _ in entries[1:])
        keys = list(dict.fromkeys(key for _, key in entries))
        best = preferred.get(code)
        if best is not None:
            keys.remove(best)
            keys.insert(0, best)
        facts[code] = Fact(code=code, status="conflict" if conflict else "known", value=None if conflict else value,
                           unit=UNITS.get(code), source="ai", evidence_segment_ids=keys)
    return facts


class LocalTriage:
    def __init__(
        self, corpus: ScenarioCorpus, encode: Callable[[str], Sequence[float]],
        extract: Callable[[list[TranscriptSegment]], Observations], *, timeout_seconds: float = DEFAULT_ANALYSIS_TIMEOUT,
        extract_only: bool = False,
    ):
        if timeout_seconds <= 0:
            raise ValueError("Analysis timeout must be positive")
        self._corpus = corpus
        self._encode = encode
        self._extract = extract
        self._timeout_seconds = timeout_seconds
        self._worker = Lock()
        self._extract_only = extract_only
        self._passages = {} if extract_only else {scenario.id: tuple(encode("passage: " + scenario.retrieval_text))
                          for scenario in corpus.scenarios}

    def query_vector(self, text: str) -> tuple[float, ...]:
        if not self._worker.acquire(blocking=False):
            raise AIUnavailable("Local encoder busy")
        try:
            return tuple(self._encode("query: " + text))
        finally:
            self._worker.release()

    def _output(
        self, data: TriageInput, status: AnalysisStatus, reason: str, *, facts: Iterable[Fact] = (),
        questions: Iterable[Question] = (), priority: Priority | None = None, evidence: Iterable[UUID] = (),
    ) -> TriageOutput:
        return TriageOutput(
            call_id=data.call_id, based_on_transcript_revision=data.transcript_revision,
            based_on_input_revision=data.input_revision, facts=list(facts), questions=list(questions),
            suggestion=TriageSuggestion(status=status, priority=priority, reasons=[reason],
                                        evidence_segment_ids=list(evidence), protocol_version=data.protocol_version),
        )

    async def analyze(self, data: TriageInput) -> TriageOutput:
        if data.protocol_version != self._corpus.protocol_version:
            return self._output(
                data,
                "insufficient_data",
                "Учебный протокол этой версии недоступен.",
            )

        try:
            async with asyncio.timeout(self._timeout_seconds):
                return await asyncio.to_thread(self._run, data)

        except (TimeoutError, AIUnavailable):
            evidence, turns = await asyncio.to_thread(
                self._collect_evidence,
                data,
            )

            return self._fallback(data, evidence, turns)

    def _run(self, data: TriageInput) -> TriageOutput:
        if not self._worker.acquire(blocking=False):
            raise AIUnavailable("Local analysis worker is busy")

        try:
            return self._analyze(data)
        finally:
            self._worker.release()

    def _collect_evidence(
        self,
        data: TriageInput,
    ) -> tuple[
        dict[str, list[tuple[Value, UUID]]],
        list[TranscriptSegment],
    ]:
        evidence: dict[str, list[tuple[Value, UUID]]] = {}
        turns: list[TranscriptSegment] = []
        caller_label_until = -1
        pressure_context_until = -1

        for turn in sorted(
            data.transcript,
            key=lambda row: (row.start_ms, row.id),
        ):
            usable = (
                turn.confidence is None
                or turn.confidence >= MIN_ASR_CONFIDENCE
            )

            follows_caller_label = turn.start_ms <= caller_label_until
            caller_label_until = -1
            if turn.speaker == "dispatcher":
                pressure_context_until = (
                    turn.end_ms + 15_000
                    if usable and "давлен" in turn.text.casefold()
                    else -1
                )
                continue

            if not usable:
                continue

            turns.append(turn)

            if re.search(r"\bдавление[?:.,!]?\s*$", turn.text, re.I):
                caller_label_until = turn.end_ms + 15_000
            grounded = ground_facts(
                turn.text,
                asked_pressure=turn.start_ms <= pressure_context_until,
            )
            if follows_caller_label:
                # A preceding explicit label can be separated from its value by
                # Whisper punctuation. Only accept a pair at the start of this reply.
                continuation = re.match(
                    r"^\s*(?:(?:присутствует|составляет|примерно|около)\s*,?\s*)?"
                    r"(?P<pair>\d{2,3}\s*(?:на|/)\s*\d{2,3})(?=\s*(?:[.!;](?!\d)|$))",
                    turn.text, re.I,
                )
                if continuation:
                    values = ground_facts(continuation["pair"], asked_pressure=True).get("blood_pressure", [])
                    for value in values:
                        pressures = grounded.setdefault("blood_pressure", [])
                        if value not in pressures:
                            pressures.append(value)

            for code, values in grounded.items():
                evidence.setdefault(code, []).extend(
                    (value, turn.id) for value in values
                )

        return evidence, turns

    def _select_model_turns(
        self,
        evidence: dict[str, list[tuple[Value, UUID]]],
        turns: list[TranscriptSegment],
    ) -> list[TranscriptSegment]:
        max_turns = 20
        max_chars = 1200

        evidence_ids = {
            segment_id
            for entries in evidence.values()
            for _, segment_id in entries
        }

        selected: list[TranscriptSegment] = []
        seen_texts: set[str] = set()
        total_chars = 0

        # Prefer recent evidence for the optional model ranking.
        for turn in reversed(turns):
            if turn.id not in evidence_ids:
                continue

            normalized_text = " ".join(
                turn.text.casefold().split()
            )

            if normalized_text in seen_texts:
                continue

            size = len(turn.text) + 8

            if total_chars + size > max_chars:
                continue

            seen_texts.add(normalized_text)
            selected.append(turn)
            total_chars += size

            if len(selected) >= max_turns:
                break

        # Restore chronological order.
        return list(reversed(selected))

    def _fallback(
        self,
        data: TriageInput,
        evidence: dict[str, list[tuple[Value, UUID]]],
        turns: list[TranscriptSegment],
    ) -> TriageOutput:
        observations = Observations(
            symptoms=[],
            numbers=[],
            pressures=[],
        )

        verified = _combine_grounded(
            evidence,
            observations,
            turns,
        )

        manual_codes = {
            fact.code
            for fact in data.manual_facts
            if fact.source == "dispatcher"
        }

        facts = [
            fact
            for code, fact in verified.items()
            if code not in manual_codes
        ]

        if not verified:
            return self._output(
                data,
                "unavailable",
                "Локальный анализ недоступен. "
                "Продолжите обработку вручную.",
            )

        return self._output(
            data,
            "insufficient_data",
            "Локальная модель недоступна или превышено "
            "время анализа. Отображены предварительные "
            "факты из расшифровки. "
            "Требуется проверка диспетчером.",
            facts=facts,
        )

    def _analyze(self, data: TriageInput) -> TriageOutput:
        evidence, turns = self._collect_evidence(data)

        if evidence:
            relevant_turns = self._select_model_turns(
                evidence,
                turns,
            )

            if relevant_turns:
                try:
                    observations = self._extract(relevant_turns)

                except AIUnavailable:
                    return self._fallback(
                        data,
                        evidence,
                        turns,
                    )
            else:
                observations = Observations(
                    symptoms=[],
                    numbers=[],
                    pressures=[],
                )

            verified = _combine_grounded(
                evidence,
                observations,
                relevant_turns,
            )

        else:
            verified = {}

        manual = {
            fact.code: fact
            for fact in data.manual_facts
            if fact.source == "dispatcher"
        }

        effective = {**verified, **manual}

        facts = [
            fact
            for code, fact in verified.items()
            if code not in manual
        ]

        if self._extract_only:
            return self._output(data, "insufficient_data", "Факты извлечены; сценарий проверяется отдельно.", facts=facts)

        applicable = [
            scenario
            for scenario in self._corpus.scenarios
            if (
                complaint := effective.get(
                    scenario.primary_fact_code
                )
            ) is not None
            and complaint.status == "known"
            and complaint.value is True
        ]

        if not applicable:
            return self._output(
                data,
                "insufficient_data",
                "Подходящий учебный сценарий не подтверждён.",
                facts=facts,
            )

        query = "query: " + " ".join(
            turn.text for turn in turns
        )

        if not turns:
            if len(applicable) != 1:
                return self._output(
                    data,
                    "insufficient_data",
                    "Для выбора сценария не хватает сведений.",
                    facts=facts,
                )

            scenario = applicable[0]

        else:
            try:
                vector = tuple(self._encode(query))

                scores = {
                    item.id: fsum(
                        a * b
                        for a, b in zip(
                            vector,
                            self._passages[item.id],
                            strict=True,
                        )
                    )
                    for item in applicable
                }

                if not vector or not all(
                    map(isfinite, scores.values())
                ):
                    raise ValueError("Invalid embedding score")

            except Exception:
                return self._fallback(
                    data,
                    evidence,
                    turns,
                )

            scenario = max(
                applicable,
                key=lambda item: scores[item.id],
            )

        questions = []

        for step in scenario.steps:
            fact = effective.get(step.fact_code)

            status = (
                {
                    "known": "answered",
                    "conflict": "needs_review",
                }.get(fact.status, "unanswered")
                if fact
                else "unanswered"
            )

            questions.append(
                Question(
                    id=step.id,
                    text=step.text,
                    fact_code=step.fact_code,
                    status=status,
                )
            )

        rule = scenario.approved_rule

        if rule is None:
            reason = (
                "Учебный протокол ожидает согласования."
                if self._corpus.review_status == "draft"
                else "В учебном сценарии отсутствует "
                     "утверждённое правило срочности."
            )

            return self._output(
                data,
                "insufficient_data",
                reason,
                facts=facts,
                questions=questions,
            )

        evidence_ids = []

        conditions = {
            **rule.when,
            scenario.primary_fact_code: True,
        }

        for code, value in conditions.items():
            fact = verified.get(code)
            current = effective.get(code)

            if (
                fact is None
                or fact.status != "known"
                or current is None
                or current.status != "known"
                or not _same_value(fact.value, value)
                or not _same_value(current.value, value)
            ):
                return self._output(
                    data,
                    "insufficient_data",
                    "Условие учебной срочности "
                    "не подтверждено репликами.",
                    facts=facts,
                    questions=questions,
                )

            evidence_ids.extend(fact.evidence_segment_ids)

        return self._output(
            data,
            "ready",
            rule.reason,
            facts=facts,
            questions=questions,
            priority=rule.priority,
            evidence=dict.fromkeys(evidence_ids),
        )



def create_local_triage(corpus_path: Path, model_dir: Path, *, ollama_url: str = "http://127.0.0.1:11434",
                        ollama_model: str = "qwen2.5:3b-instruct", ollama_timeout: float = DEFAULT_OLLAMA_TIMEOUT,
                        analysis_timeout: float = DEFAULT_ANALYSIS_TIMEOUT, extract_only: bool = False) -> LocalTriage:
    """Load the approved or draft corpus and models once at backend startup."""
    corpus = ScenarioCorpus.model_validate_json(corpus_path.read_bytes())
    provider = LocalOllama(ollama_url, model=ollama_model, timeout_seconds=ollama_timeout)
    encoder = E5Encoder(model_dir)
    return LocalTriage(corpus, encoder.encode, provider.extract, timeout_seconds=analysis_timeout, extract_only=extract_only)
