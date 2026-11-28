"""Persist final segments under the same dispatcher lock as REST mutations."""
from uuid import UUID

from backend.app.core.database import async_session_maker
from backend.app.core.errors import AppError
from backend.app.models import TranscriptSegment as SegmentRow
from backend.app.repositories.calls import CallRepository
from backend.app.repositories.dispatch import DispatchRepository
from backend.app.repositories.shifts import ShiftRepository
from backend.app.schemas.models import SpeechBatch, TranscriptSegment
from backend.app.services.calls import CallService


class SpeechStore:
    def __init__(self, dispatcher_id: UUID, call_id: UUID):
        self.dispatcher_id = dispatcher_id
        self.call_id = call_id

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
                for raw in batches:
                    batch = SpeechBatch.model_validate(raw.model_dump())
                    if batch.call_id != self.call_id:
                        raise ValueError("Speech adapter returned a different call")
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
                if added or call.speech_status != status:
                    call.speech_status = status
                    call.revision += 1
                    dispatch.audit(user, "speech.updated", call.id, call_id=call.id,
                                   revision_before=before, revision_after=call.revision)
                return True
