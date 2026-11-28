from datetime import UTC, datetime
from uuid import UUID

from backend.app.core.errors import AppError
from backend.app.models import Call
from backend.app.repositories.calls import CallRepository
from backend.app.repositories.dispatch import DispatchRepository
from backend.app.repositories.shifts import ShiftRepository
from backend.app.schemas.models import (CallCancel, CallCreate, CallDetail, CallPage, CallStatus, CallSummary,
                                       Contact, Fact, Question, TranscriptSegment, TriageDecision, TriageSuggestion)


def summary(call: Call, priority: str | None = None) -> CallSummary:
    return CallSummary(id=call.id, shift_id=call.shift_id, dispatcher_id=call.dispatcher_id,
                       status=call.status, source=call.source, started_at=call.started_at,
                       ended_at=call.ended_at, confirmed_priority=priority)


class CallService:
    def __init__(self, dispatch: DispatchRepository, shifts: ShiftRepository, calls: CallRepository):
        self.dispatch, self.shifts, self.calls = dispatch, shifts, calls

    async def _detail(self, call: Call) -> CallDetail:
        assessment = await self.calls.assessment(call.id, call.analysis_revision)
        decision_row = await self.calls.decision(call.id)
        decision = TriageDecision.model_validate(decision_row, from_attributes=True) if decision_row else None
        suggestion = TriageSuggestion(status="pending", priority=None)
        questions = []
        if (assessment is not None and call.analyzed_input_revision == call.analysis_input_revision
                and assessment.based_on_input_revision == call.analysis_input_revision
                and assessment.based_on_transcript_revision == call.transcript_revision):
            suggestion = TriageSuggestion.model_validate(assessment, from_attributes=True)
            questions = [Question.model_validate(item) for item in assessment.questions]
        return CallDetail(
            call=summary(call, decision.priority if decision else None), revision=call.revision,
            transcript_revision=call.transcript_revision, analysis_revision=call.analysis_revision,
            analyzed_transcript_revision=call.analyzed_transcript_revision,
            analysis_input_revision=call.analysis_input_revision, analyzed_input_revision=call.analyzed_input_revision,
            speech_status=call.speech_status, contact=Contact(callback_phone=call.callback_phone, location=call.location),
            transcript=[TranscriptSegment.model_validate(row, from_attributes=True) for row in await self.calls.transcript(call.id)],
            facts=[Fact.model_validate(row, from_attributes=True) for row in await self.calls.facts(call.id)],
            questions=questions, suggestion=suggestion, decision=decision,
        )

    async def _owned(self, dispatcher_id: UUID, call_id: UUID) -> Call:
        call = await self.calls.owned(dispatcher_id, call_id)
        if call is None:
            raise AppError(404, "NOT_FOUND", "Вызов не найден")
        return call

    async def create(self, dispatcher_id: UUID, body: CallCreate) -> CallDetail:
        async with self.dispatch.transaction(dispatcher_id) as user:
            shift = await self.shifts.current(dispatcher_id)
            if shift is None:
                raise AppError(409, "SHIFT_REQUIRED", "Сначала откройте смену")
            if await self.calls.active(dispatcher_id):
                raise AppError(409, "CALL_ACTIVE", "Уже есть активный вызов")
            call = Call(shift_id=shift.id, dispatcher_id=dispatcher_id, source=body.source, status="active",
                        speech_status="complete" if body.source == "manual" else "open", started_at=datetime.now(UTC),
                        revision=0, transcript_revision=0, analysis_revision=0, analysis_input_revision=0)
            await self.calls.add(call)
            self.dispatch.audit(user, "call.created", call.id, call_id=call.id, revision_after=0)
            return await self._detail(call)

    async def get(self, dispatcher_id: UUID, call_id: UUID) -> CallDetail:
        async with self.dispatch.transaction(dispatcher_id, write=False):
            return await self._detail(await self._owned(dispatcher_id, call_id))

    async def list(self, dispatcher_id: UUID, limit: int, offset: int, status: CallStatus | None) -> CallPage:
        async with self.dispatch.transaction(dispatcher_id, write=False):
            rows, total = await self.calls.page(dispatcher_id, limit, offset, status)
            return CallPage(items=[summary(call, priority) for call, priority in rows], total=total, limit=limit, offset=offset)

    async def cancel(self, dispatcher_id: UUID, call_id: UUID, body: CallCancel) -> CallDetail:
        async with self.dispatch.transaction(dispatcher_id) as user:
            call = await self._owned(dispatcher_id, call_id)
            if call.status != "active":
                raise AppError(409, "CALL_NOT_ACTIVE", "Вызов уже закрыт")
            if body.expected_revision != call.revision:
                raise AppError(409, "REVISION_CONFLICT", "Данные вызова изменились", retryable=True)
            before = call.revision
            call.status = "cancelled"
            call.ended_at = max(datetime.now(UTC), call.started_at)
            if call.speech_status in ("open", "draining"):
                call.speech_status = "failed"
            call.revision += 1
            self.dispatch.audit(user, "call.cancelled", call.id, call_id=call.id, reason=body.reason,
                                revision_before=before, revision_after=call.revision)
            return await self._detail(call)
