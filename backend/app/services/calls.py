from datetime import UTC, datetime
from uuid import UUID

from backend.app.core.errors import AppError
from backend.app.models import Call, CallCard as CardRow, TriageDecision as DecisionRow
from backend.app.repositories.calls import CallRepository
from backend.app.repositories.dispatch import DispatchRepository
from backend.app.repositories.shifts import ShiftRepository
from backend.app.schemas.models import (AnalysisRetry, CallCancel, CallCard, CallCreate, CallDetail, CallFinish, CallPage,
                                       CallStatus, CallSummary, Contact, ContactEdit, Fact, FactEdit, Question,
                                       TranscriptSegment, TriageDecision, TriageEdit, TriageSuggestion)
from backend.app.services.demo_facts import FIELDS, invalid_field, validate_fact
from backend.app.schemas.facts import BASE_FACT_CODES
from backend.app.schemas.models import ScenarioScript


def summary(call: Call, priority: str | None = None) -> CallSummary:
    return CallSummary(id=call.id, shift_id=call.shift_id, dispatcher_id=call.dispatcher_id,
                       status=call.status, source=call.source, started_at=call.started_at,
                       ended_at=call.ended_at, confirmed_priority=priority)


class CallService:
    def __init__(self, dispatch: DispatchRepository, shifts: ShiftRepository, calls: CallRepository):
        self.dispatch, self.shifts, self.calls = dispatch, shifts, calls

    
    async def _detail(
        self,
        call: Call,
    ) -> CallDetail:

        assessment = await self.calls.assessment(
            call.id,
            call.analysis_revision,
        )

        decision_row = await self.calls.decision(
            call.id
        )

        decision = (
            TriageDecision.model_validate(
                decision_row,
                from_attributes=True,
            )
            if decision_row
            else None
        )

        suggestion = TriageSuggestion(
            status="pending",
            priority=None,
        )

        questions = []
        script = ScenarioScript()

        facts = [
            Fact.model_validate(
                row,
                from_attributes=True,
            )
            for row in await self.calls.facts(call.id)
        ]

        if (
            call.analyzed_input_revision
            != call.analysis_input_revision
        ):

            facts = [
                fact
                for fact in facts
                if fact.source == "dispatcher"
            ]

        if (
            assessment is not None
            and call.analyzed_input_revision
            == call.analysis_input_revision
            and assessment.based_on_input_revision
            == call.analysis_input_revision
            and assessment.based_on_transcript_revision
            == call.transcript_revision
        ):

            suggestion = TriageSuggestion.model_validate(
                assessment,
                from_attributes=True,
            )

            questions = [
                Question.model_validate(item)
                for item in assessment.questions
            ]

            script = ScenarioScript.model_validate(
                assessment,
                from_attributes=True,
            )

            contact_values = {
                "callback_phone": call.callback_phone,
                "location": call.location,
            }

            for question in questions:

                if question.fact_code in contact_values:

                    question.status = (
                        "answered"
                        if (
                            contact_values[
                                question.fact_code
                            ] or ""
                        ).strip()
                        else "unanswered"
                    )

        return CallDetail(
            call=summary(
                call,
                decision.priority if decision else None,
            ),

            revision=call.revision,

            transcript_revision=(
                call.transcript_revision
            ),

            analysis_revision=call.analysis_revision,

            analyzed_transcript_revision=(
                call.analyzed_transcript_revision
            ),

            analysis_input_revision=(
                call.analysis_input_revision
            ),

            analyzed_input_revision=(
                call.analyzed_input_revision
            ),

            speech_status=call.speech_status,

            contact=Contact(
                callback_phone=call.callback_phone,
                location=call.location,
            ),

            transcript=[
                TranscriptSegment.model_validate(
                    row,
                    from_attributes=True,
                )
                for row in await self.calls.transcript(
                    call.id
                )
            ],

            facts=facts,
            questions=questions,
            suggestion=suggestion,
            decision=decision,

            scenario_id=script.scenario_id,
            scenario_version=script.scenario_version,
            script_steps=script.script_steps,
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

    @staticmethod
    def _check_edit(call: Call, expected_revision: int) -> None:
        if call.status != "active":
            raise AppError(409, "CALL_NOT_ACTIVE", "Вызов уже закрыт")
        if call.revision != expected_revision:
            raise AppError(409, "REVISION_CONFLICT", "Данные вызова изменились", retryable=True)

    async def edit_contact(self, dispatcher_id: UUID, call_id: UUID, body: ContactEdit) -> CallDetail:
        async with self.dispatch.transaction(dispatcher_id) as user:
            call = await self._owned(dispatcher_id, call_id)
            self._check_edit(call, body.expected_revision)
            before = call.revision
            call.callback_phone = body.contact.callback_phone
            call.location = body.contact.location
            call.revision += 1
            self.dispatch.audit(user, "call.contact_edited", call.id, call_id=call.id,
                                revision_before=before, revision_after=call.revision)
            return await self._detail(call)

    async def edit_fact(self, dispatcher_id: UUID, call_id: UUID, code: str, body: FactEdit) -> CallDetail:
        async with self.dispatch.transaction(dispatcher_id) as user:
            call = await self._owned(dispatcher_id, call_id)
            self._check_edit(call, body.expected_revision)
            value, unit = validate_fact(code, body)
            before = call.revision
            await self.calls.save_fact(call.id, code, status=body.status, value=value, unit=unit)
            call.revision += 1
            call.analysis_input_revision += 1
            self.dispatch.audit(user, "call.fact_edited", call.id, call_id=call.id, reason=body.reason.strip(),
                                fact_code=code, revision_before=before, revision_after=call.revision)
            return await self._detail(call)

    async def retry_analysis(self, dispatcher_id: UUID, call_id: UUID, body: AnalysisRetry) -> CallDetail:
        async with self.dispatch.transaction(dispatcher_id) as user:
            call = await self._owned(dispatcher_id, call_id)
            self._check_edit(call, body.expected_revision)
            if call.analysis_input_revision == 0:
                raise AppError(409, "ANALYSIS_INPUT_REQUIRED", "Сначала добавьте учебные данные")
            detail = await self._detail(call)
            if detail.suggestion.status == "pending":
                return detail
            if detail.suggestion.status != "unavailable":
                raise AppError(409, "ANALYSIS_ALREADY_CURRENT", "Анализ уже актуален")
            before = call.revision
            # Explicit retry invalidates the previous unavailable result, never the manual facts.
            call.analysis_input_revision += 1
            call.revision += 1
            self.dispatch.audit(user, "analysis.retry_requested", call.id, call_id=call.id,
                                revision_before=before, revision_after=call.revision)
            return await self._detail(call)

    async def confirm_decision(self, dispatcher_id: UUID, call_id: UUID, body: TriageEdit) -> CallDetail:
        """Record the operator's explicit choice; never calculate a priority here."""
        async with self.dispatch.transaction(dispatcher_id) as user:
            call = await self._owned(dispatcher_id, call_id)
            self._check_edit(call, body.expected_revision)
            if body.reviewed_analysis_revision != call.analysis_revision:
                raise AppError(409, "REVISION_CONFLICT", "Версия анализа изменилась", retryable=True)
            if not body.reason.strip():
                raise invalid_field("reason", "Укажите причину ручного решения")
            before = call.revision
            call.revision += 1
            await self.calls.add_decision(DecisionRow(call_id=call.id, call_revision=call.revision,
                priority=body.priority, decided_at=datetime.now(UTC), decided_by=user.id,
                reviewed_analysis_revision=body.reviewed_analysis_revision, reason=body.reason.strip()))
            self.dispatch.audit(user, "call.decision_recorded", call.id, call_id=call.id,
                                revision_before=before, revision_after=call.revision)
            return await self._detail(call)

    async def finish(self, dispatcher_id: UUID, call_id: UUID, body: CallFinish) -> CallCard:
        async with self.dispatch.transaction(dispatcher_id) as user:
            call = await self._owned(dispatcher_id, call_id)
            self._check_edit(call, body.expected_revision)
            if call.speech_status not in ("complete", "failed"):
                raise AppError(409, "AUDIO_NOT_DRAINED", "Сначала завершите аудиопоток")
            decision_row = await self.calls.decision(call.id)
            if (decision_row is None or decision_row.reviewed_analysis_revision != call.analysis_revision
                    or decision_row.call_revision != call.revision):
                raise AppError(409, "DECISION_REQUIRED", "Подтвердите решение на актуальных данных")
            if await self.calls.card(call.id) is not None:
                raise AppError(409, "CALL_NOT_ACTIVE", "Итоговая карточка уже существует")
            # No approved clinical protocol or complete AI integration exists yet.
            # A human must explicitly acknowledge this demo/manual fallback.
            reason = (body.manual_override_reason or "").strip()
            if not reason:
                raise AppError(409, "MISSING_REQUIRED_FIELDS", "Для учебного ручного завершения укажите причину")
            detail = await self._detail(call)
            known = {fact.code for fact in detail.facts if fact.status == "known"}
            # Optional scenario-specific fields only belong to the relevant card.
            relevant = BASE_FACT_CODES | {q.fact_code for q in detail.questions if q.fact_code in FIELDS} | {f.code for f in detail.facts if f.code in FIELDS}
            missing = sorted(relevant - known)
            if not (call.callback_phone or "").strip():
                missing.append("callback_phone")
            if not (call.location or "").strip():
                missing.append("location")
            created_at = max(datetime.now(UTC), call.started_at)
            decision = TriageDecision.model_validate(decision_row, from_attributes=True)
            card = CallCard(call_id=call.id, created_at=created_at, contact=detail.contact,
                            priority=decision.priority, facts=detail.facts, missing_fact_codes=missing,
                            decision=decision, manual_override_reason=reason, protocol_notes=[])
            before = call.revision
            call.status = "completed"
            call.ended_at = created_at
            call.revision += 1
            await self.calls.add_card(CardRow(call_id=call.id, created_at=created_at,
                                              snapshot=card.model_dump(mode="json")))
            self.dispatch.audit(user, "call.finished", call.id, call_id=call.id,
                                revision_before=before, revision_after=call.revision)
            return card

    async def get_card(self, dispatcher_id: UUID, call_id: UUID) -> CallCard:
        async with self.dispatch.transaction(dispatcher_id, write=False):
            call = await self._owned(dispatcher_id, call_id)
            card = await self.calls.card(call.id)
            if card is None or call.status != "completed":
                raise AppError(404, "NOT_FOUND", "Итоговая карточка не найдена")
            return CallCard.model_validate(card.snapshot)
