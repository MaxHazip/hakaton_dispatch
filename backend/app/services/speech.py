"""Persist final segments under the same dispatcher lock as REST mutations."""
from uuid import UUID

from backend.app.core.database import async_session_maker
from backend.app.core.errors import AppError
from backend.app.models import TranscriptSegment as SegmentRow, CallFact, TriageAssessment
from backend.app.repositories.calls import CallRepository
from backend.app.repositories.dispatch import DispatchRepository
from backend.app.repositories.shifts import ShiftRepository
from backend.app.schemas.models import SpeechBatch, TranscriptSegment
from backend.app.services.calls import CallService
from backend.app.services.demo_extraction import extract_explicit_age


class SpeechStore:
    def __init__(self, dispatcher_id: UUID, call_id: UUID, analysis=None, acoustics=None):
        self.dispatcher_id = dispatcher_id
        self.call_id = call_id
        self.analysis = analysis
        self.acoustics = acoustics

    async def snapshot(self):
        async with async_session_maker() as session:
            service = CallService(DispatchRepository(session), ShiftRepository(session), CallRepository(session))
            return await service.get(self.dispatcher_id, self.call_id)

    async def transition(self, status: str, batches=()):
        """Commit new final segments and a speech state atomically, never modify closed calls."""
        async with async_session_maker() as session:
            dispatch = DispatchRepository(session)
            calls = CallRepository(session)
            async with dispatch.transaction(self.dispatcher_id) as user:
                call = await calls.owned(self.dispatcher_id, self.call_id)
                if call is None:
                    raise AppError(404, "NOT_FOUND", "Вызов не найден")
                if call.status != "active" or call.source == "manual":
                    return False
                if call.speech_status not in ("open", "draining"):
                    return False
                if status not in {"open", "draining", "complete", "failed"}:
                    raise ValueError("Invalid speech state")
                if status == "open" and call.speech_status != "open":
                    return False
                if status == "complete" and call.speech_status != "draining":
                    return False
                added = False
                windows = []
                shift_id = call.shift_id
                for raw in batches:
                    batch = SpeechBatch.model_validate(raw.model_dump())
                    if batch.call_id != self.call_id:
                        raise ValueError("Speech adapter returned a different call")
                    if (self.acoustics is not None and call.source == "demo_replay"
                            and batch.dispatcher_acoustics is not None):
                        windows.append(batch.dispatcher_acoustics.features)
                    for segment in batch.final_segments:
                        if segment.end_ms > 720000:
                            raise ValueError("Segment exceeds demo duration")
                        existing = await session.get(SegmentRow, segment.id)
                        if existing is not None:
                            if existing.call_id != self.call_id or TranscriptSegment.model_validate(existing, from_attributes=True) != segment:
                                raise ValueError("Conflicting final segment ID")
                            continue
                        session.add(SegmentRow(call_id=self.call_id, **segment.model_dump()))
                        await session.flush()
                        added = True
                before = call.revision
                if added:
                    call.transcript_revision += 1
                    call.analysis_input_revision += 1
                if added and self.analysis is None:
                    segments = [TranscriptSegment.model_validate(row, from_attributes=True)
                                for row in await calls.transcript(call.id)]
                    age = extract_explicit_age(segments)
                    row = await session.get(CallFact, (call.id, "age"))
                    if row is None or row.source != "dispatcher":
                        if row is None:
                            row = CallFact(call_id=call.id, code="age")
                            session.add(row)
                        row.status, row.value, row.unit = age.status, age.value, age.unit
                        row.source, row.evidence_segment_ids = age.source, age.evidence_segment_ids
                    call.analysis_revision += 1
                    call.analyzed_input_revision = call.analysis_input_revision
                    call.analyzed_transcript_revision = call.transcript_revision
                    session.add(TriageAssessment(call_id=call.id, revision=call.analysis_revision,
                        based_on_input_revision=call.analysis_input_revision,
                        based_on_transcript_revision=call.transcript_revision, status="insufficient_data",
                        priority=None, protocol_version="demo-data-entry-v1", reasons=["Полный AI-анализ не подключён; доступно ограниченное учебное извлечение возраста и ручной ввод"],
                        evidence_segment_ids=[], questions=[]))
                if added or call.speech_status != status:
                    call.speech_status = status
                    call.revision += 1
                    dispatch.audit(user, "speech.updated", call.id, call_id=call.id,
                                   revision_before=before, revision_after=call.revision)
        if self.acoustics is not None:
            if status in ("complete", "failed"):
                self.acoustics.discard(self.dispatcher_id, self.call_id)
            else:
                for features in windows:
                    self.acoustics.publish(self.dispatcher_id, shift_id, self.call_id, features)
        if added and self.analysis is not None:
            self.analysis.schedule(self.dispatcher_id, self.call_id)
        return True
