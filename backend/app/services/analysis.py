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

logger = logging.getLogger(__name__)
PROTOCOL = "demo-data-entry-v1"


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

    async def apply(self, dispatcher_id: UUID, data: TriageInput, facts: list[Fact] | None) -> bool:
        async with async_session_maker() as session:
            dispatch = DispatchRepository(session)
            async with dispatch.transaction(dispatcher_id) as user:
                call = await CallRepository(session).owned(dispatcher_id, data.call_id)
                if (call is None or call.status != "active" or call.transcript_revision != data.transcript_revision
                        or call.analysis_input_revision != data.input_revision or call.analyzed_input_revision == data.input_revision):
                    return False
                current = (await session.scalars(select(CallFact).where(CallFact.call_id == call.id))).all()
                by_code = {row.code: row for row in current}
                incoming = {fact.code: fact for fact in facts or []}
                for row in current:
                    if row.source == "ai" and row.code not in incoming:
                        await session.delete(row)
                for code, fact in incoming.items():
                    row = by_code.get(code)
                    if row is not None and row.source == "dispatcher":
                        continue
                    if row is None:
                        row = CallFact(call_id=call.id, code=code)
                        session.add(row)
                    row.status, row.unit = fact.status, fact.unit
                    row.value = fact.value.model_dump(mode="json") if isinstance(fact.value, Pressure) else fact.value
                    row.source, row.evidence_segment_ids = "ai", fact.evidence_segment_ids
                before = call.revision
                call.analysis_revision += 1
                call.analyzed_input_revision = data.input_revision
                call.analyzed_transcript_revision = data.transcript_revision
                call.revision += 1
                session.add(TriageAssessment(call_id=call.id, revision=call.analysis_revision,
                    based_on_input_revision=data.input_revision, based_on_transcript_revision=data.transcript_revision,
                    status="unavailable" if facts is None else "insufficient_data", priority=None,
                    protocol_version=PROTOCOL, reasons=["Анализ недоступен; проверьте расшифровку вручную" if facts is None else
                        "Факты требуют проверки. Учебный протокол не утверждён; срочность выбирает диспетчер"],
                    evidence_segment_ids=[], questions=[]))
                dispatch.audit(user, "analysis.updated", call.id, call_id=call.id,
                               revision_before=before, revision_after=call.revision)
                return True


class AnalysisCoordinator:
    """One task per call, bounded concurrency, coalesce repeated input changes."""
    def __init__(self, port: TriagePort, store=None, timeout: float = 5):
        self.port, self.store, self.timeout = port, store or AnalysisStore(), timeout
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

    async def _run(self, dispatcher_id: UUID, call_id: UUID):
        try:
            while call_id in self.dirty:
                self.dirty.discard(call_id)
                async with self.limit:
                    data = await self.store.input(dispatcher_id, call_id)
                    if data is None:
                        continue
                    try:
                        async with asyncio.timeout(self.timeout):
                            output = await self.port.analyze(data.model_copy(deep=True))
                        facts = validated_facts(data, output)
                        if output.suggestion.status == "unavailable":
                            facts = None
                    except Exception as exc:
                        logger.warning("Analysis adapter failed: %s", type(exc).__name__)
                        facts = None
                    await self.store.apply(dispatcher_id, data, facts)
        except Exception as exc:
            logger.warning("Analysis task failed: %s", type(exc).__name__)
        finally:
            self.dirty.discard(call_id)
            self.tasks.pop(call_id, None)

    async def close(self):
        self.closed = True
        tasks = list(self.tasks.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
