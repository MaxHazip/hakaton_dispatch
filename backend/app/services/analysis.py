"""Integration boundary for synthetic data extraction; no clinical decisions."""
import asyncio
import logging
from uuid import UUID

from sqlalchemy import select

from backend.app.ai.ports import TriagePort
from backend.app.core.database import async_session_maker
from backend.app.models import Call, CallFact, TriageAssessment, User
from backend.app.repositories.calls import CallRepository
from backend.app.repositories.dispatch import DispatchRepository
from backend.app.schemas.models import Fact, Pressure, TranscriptSegment, TriageInput, TriageOutput
from backend.app.services.demo_facts import FIELDS
from backend.app.schemas.facts import valid_fact_value

from dataclasses import dataclass, field
from collections.abc import Mapping

from backend.app.ai.triage import ScenarioCorpus
from backend.app.schemas.models import ScenarioScript, TriageSuggestion
from backend.app.services.priority_validation import verified_priority
from time import perf_counter

from backend.app.services.script_validation import (
    ValidatedScript,
    validate_script,
)

logging.basicConfig(level=logging.INFO)

logger = logging.getLogger(__name__)
PROTOCOL = "demo-data-entry-v1"

@dataclass
class ValidatedAnalysis:

    facts: list[Fact]
    catalog_message: str | None = None
    suggestion: TriageSuggestion | None = None

    script: ValidatedScript = field(
        default_factory=lambda: ValidatedScript(
            script=ScenarioScript(),
            questions=[],
        )
    )


def validated_facts(data: TriageInput, output: TriageOutput) -> list[Fact]:
    output = TriageOutput.model_validate(output.model_dump())
    if (output.call_id != data.call_id or output.based_on_input_revision != data.input_revision
            or output.based_on_transcript_revision != data.transcript_revision):
        raise ValueError("Analysis identity mismatch")
    segment_ids = {segment.id for segment in data.transcript}
    seen = set()
    result = []
    for fact in output.facts:
        if fact.code in seen or fact.code not in FIELDS or fact.source != "ai":
            raise ValueError("Invalid fact code or source")
        seen.add(fact.code)
        if not set(fact.evidence_segment_ids) <= segment_ids:
            raise ValueError("Evidence outside the current input")
        _, unit = FIELDS[fact.code]
        if fact.status == "known" and not valid_fact_value(fact.code, fact.value):
            raise ValueError("Invalid fact type")
        if fact.unit not in (None, unit):
            raise ValueError("Invalid unit")
        result.append(fact.model_copy(update={"unit": unit}))
    # Only extract data. Provider recommendations, priorities and questions are
    # not published by this unvalidated demonstration integration.
    return result

def validate_analysis(
    data: TriageInput,
    output: TriageOutput,
    corpus: ScenarioCorpus | None = None,
    allowed_versions: Mapping[str, str] | None = None,
    approved_priority_versions: Mapping[str, str] | None = None,
) -> ValidatedAnalysis | None:

    facts = validated_facts(data, output)

    if output.suggestion.status == "unavailable":
        return None

    result = ValidatedAnalysis(facts=facts)
    # Only expose fixed diagnostic messages, never arbitrary provider advice.
    diagnostics = {'Не подтверждена жалоба, для которой есть сценарий в каталоге.', 'Поиск в базе знаний недоступен.', 'В индексе нет подходящего проверенного шаблона. Проверьте индексацию.'}
    result.catalog_message = next((r for r in output.suggestion.reasons if r in diagnostics), None)

    if corpus is None or not allowed_versions:
        return result

    if output.scenario_id is None:
        return result

    allowed_version = allowed_versions.get(
        output.scenario_id
    )

    if (
        allowed_version is None
        or allowed_version != output.scenario_version
    ):
        return result

    try:

        result.script = validate_script(
            data=data,
            output=output,
            facts=facts,
            corpus=corpus,
            allowed_scenario_ids=frozenset(
                allowed_versions
            ),
        )

    except ValueError as exc:

        logger.warning(
            "Analysis script rejected: %s",
            type(exc).__name__,
        )

    if result.script.script.scenario_id is not None:
        result.suggestion = verified_priority(data, facts, corpus, result.script.script,
                                              approved_priority_versions or {})

    return result



class AnalysisStore:
    async def pending(self) -> list[tuple[UUID, UUID]]:
        """Recover persisted input revisions after a process restart or lost scheduling event."""
        async with async_session_maker() as session:
            rows = await session.execute(select(Call.dispatcher_id, Call.id).join(User, User.id == Call.dispatcher_id)
                .where(Call.status == "active", User.role == "dispatcher", User.is_active.is_(True),
                       Call.analysis_input_revision > 0,
                       Call.analyzed_input_revision.is_distinct_from(Call.analysis_input_revision))
                .order_by(Call.started_at, Call.id).limit(32))
            return [tuple(row) for row in rows.all()]

    async def input(self, dispatcher_id: UUID, call_id: UUID) -> TriageInput | None:
        async with async_session_maker() as session:
            async with DispatchRepository(session).transaction(dispatcher_id, write=False):
                repo = CallRepository(session)
                call = await repo.owned(dispatcher_id, call_id)
                if call is None or call.status != "active" or call.analyzed_input_revision == call.analysis_input_revision:
                    return None
                return TriageInput(call_id=call.id, transcript_revision=call.transcript_revision,
                    input_revision=call.analysis_input_revision, protocol_version=PROTOCOL,
                    transcript=[TranscriptSegment.model_validate(row, from_attributes=True) for row in await repo.transcript(call.id)],
                    manual_facts=[Fact.model_validate(row, from_attributes=True) for row in await repo.facts(call.id) if row.source == "dispatcher"])

    
    async def apply(
        self,
        dispatcher_id: UUID,
        data: TriageInput,
        analysis: ValidatedAnalysis | None,
    ) -> bool:

        async with async_session_maker() as session:

            dispatch = DispatchRepository(session)

            async with dispatch.transaction(
                dispatcher_id
            ) as user:

                call = await CallRepository(
                    session
                ).owned(
                    dispatcher_id,
                    data.call_id,
                )

                if (
                    call is None
                    or call.status != "active"
                    or call.transcript_revision
                    != data.transcript_revision
                    or call.analysis_input_revision
                    != data.input_revision
                    or call.analyzed_input_revision
                    == data.input_revision
                ):
                    return False

                facts = (
                    analysis.facts
                    if analysis is not None
                    else []
                )

                script = (
                    analysis.script
                    if analysis is not None
                    else ValidatedScript(
                        script=ScenarioScript(),
                        questions=[],
                    )
                )

                current = (
                    await session.scalars(
                        select(CallFact).where(
                            CallFact.call_id == call.id
                        )
                    )
                ).all()

                by_code = {
                    row.code: row
                    for row in current
                }

                incoming = {
                    fact.code: fact
                    for fact in facts
                }

                # Удаляем устаревшие AI-факты.
                for row in current:

                    if (
                        row.source == "ai"
                        and analysis is not None
                        and call.analyzed_transcript_revision != data.transcript_revision
                        and row.code not in incoming
                    ):
                        await session.delete(row)

                # Добавляем или обновляем AI-факты.
                for code, fact in incoming.items():

                    row = by_code.get(code)

                    if (
                        row is not None
                        and row.source == "dispatcher"
                    ):
                        continue

                    if row is None:

                        row = CallFact(
                            call_id=call.id,
                            code=code,
                        )

                        session.add(row)

                    row.status = fact.status
                    row.unit = fact.unit

                    row.value = (
                        fact.value.model_dump(mode="json")
                        if isinstance(fact.value, Pressure)
                        else fact.value
                    )

                    row.source = "ai"
                    row.evidence_segment_ids = (
                        fact.evidence_segment_ids
                    )

                # Обновляем ревизии вызова.
                before = call.revision

                call.analysis_revision += 1

                call.analyzed_input_revision = (
                    data.input_revision
                )

                call.analyzed_transcript_revision = (
                    data.transcript_revision
                )

                call.revision += 1

                if analysis is None:

                    status = "unavailable"

                    reasons = [
                        "Анализ недоступен. "
                        "Продолжите заполнение вручную."
                    ]

                elif analysis.suggestion is not None:
                    status = analysis.suggestion.status
                    reasons = analysis.suggestion.reasons

                elif script.script.scenario_id is not None:

                    status = "insufficient_data"

                    reasons = [
                        "Доступен учебный шаблон вопросов.",
                        "Срочность определяет диспетчер.",
                    ]

                else:

                    status = "insufficient_data"

                    reasons = [
                        analysis.catalog_message or "Факты требуют проверки.",
                        "Доступно ручное заполнение.",
                        "Срочность определяет диспетчер.",
                    ]

                assessment = TriageAssessment(
                    call_id=call.id,
                    revision=call.analysis_revision,

                    based_on_input_revision=(
                        data.input_revision
                    ),

                    based_on_transcript_revision=(
                        data.transcript_revision
                    ),

                    status=status,

                    priority=analysis.suggestion.priority if analysis and analysis.suggestion else None,

                    protocol_version=data.protocol_version,

                    reasons=reasons,
                    evidence_segment_ids=analysis.suggestion.evidence_segment_ids if analysis and analysis.suggestion else [],

                    scenario_id=script.script.scenario_id,

                    scenario_version=(
                        script.script.scenario_version
                    ),

                    questions=[
                        question.model_dump(mode="json")
                        for question in script.questions
                    ],

                    script_steps=[
                        step.model_dump(mode="json")
                        for step in script.script.script_steps
                    ],
                )

                session.add(assessment)

                dispatch.audit(
                    user,
                    "analysis.updated",
                    call.id,
                    call_id=call.id,
                    revision_before=before,
                    revision_after=call.revision,
                )

                return True



class AnalysisCoordinator:
    """One task per call, bounded concurrency, coalesce repeated input changes."""
    
    def __init__(
        self,
        port: TriagePort,
        store=None,
        timeout: float = 5,
        *,
        corpus: ScenarioCorpus | None = None,
        allowed_versions: Mapping[str, str] | None = None,
        approved_priority_versions: Mapping[str, str] | None = None,
    ):
    
        self.port = port
        self.store = store or AnalysisStore()
        self.timeout = timeout
    
        self.corpus = (
            corpus.model_copy(deep=True)
            if corpus is not None
            else None
        )
    
        self.allowed_versions = dict(
            allowed_versions or {}
        )
    
        self.approved_priority_versions = dict(approved_priority_versions or {})
        self.tasks: dict[UUID, asyncio.Task] = {}
        self.dirty: set[UUID] = set()
    
        self.limit = asyncio.Semaphore(1)
        self.closed = False


    def schedule(self, dispatcher_id: UUID, call_id: UUID) -> bool:
        if self.closed:
            return False
        if call_id in self.tasks:
            self.dirty.add(call_id)
            return True
        if len(self.tasks) >= 32:
            return False
        self.dirty.add(call_id)
        self.tasks[call_id] = asyncio.create_task(self._run(dispatcher_id, call_id))
        return True

    async def recover_once(self):
        for dispatcher_id, call_id in await self.store.pending():
            if call_id not in self.tasks:
                self.schedule(dispatcher_id, call_id)

    async def recovery_loop(self):
        while not self.closed:
            try:
                await self.recover_once()
            except Exception as exc:
                logger.warning("Analysis recovery failed: %s", type(exc).__name__)
            await asyncio.sleep(10)

    
    async def _run(
        self,
        dispatcher_id: UUID,
        call_id: UUID,
    ):
        try:
            while call_id in self.dirty:

                self.dirty.discard(call_id)

                async with self.limit:

                    data = await self.store.input(
                        dispatcher_id,
                        call_id,
                    )

                    if data is None:
                        continue

                    started_at = perf_counter()

                    try:
                        async with asyncio.timeout(self.timeout):
                            output = await self.port.analyze(
                                data.model_copy(deep=True)
                            )

                        analysis = validate_analysis(
                            data=data,
                            output=output,
                            corpus=self.corpus,
                            allowed_versions=self.allowed_versions,
                            approved_priority_versions=self.approved_priority_versions,
                        )

                    except Exception as exc:

                        logger.warning(
                            "Analysis adapter failed: %s",
                            type(exc).__name__,
                        )

                        analysis = None

                    finally:

                        logger.info(
                            "AI analysis: call=%s revision=%s "
                            "segments=%s elapsed=%.3fs",
                            data.call_id,
                            data.input_revision,
                            len(data.transcript),
                            perf_counter() - started_at,
                        )

                    await self.store.apply(
                        dispatcher_id,
                        data,
                        analysis,
                    )

        except Exception as exc:

            logger.warning(
                "Analysis task failed: %s",
                type(exc).__name__,
            )

        finally:

            self.dirty.discard(call_id)
            self.tasks.pop(call_id, None)



    async def close(self):
        self.closed = True
        tasks = list(self.tasks.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
