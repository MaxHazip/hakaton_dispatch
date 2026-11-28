from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.models import Call, CallCard, CallFact, TranscriptSegment, TriageAssessment, TriageDecision


class CallRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def active(self, dispatcher_id: UUID) -> Call | None:
        return await self.session.scalar(select(Call).where(Call.dispatcher_id == dispatcher_id, Call.status == "active"))

    async def owned(self, dispatcher_id: UUID, call_id: UUID) -> Call | None:
        return await self.session.scalar(select(Call).where(Call.id == call_id, Call.dispatcher_id == dispatcher_id))

    async def add(self, call: Call) -> None:
        self.session.add(call)
        await self.session.flush()

    async def page(self, dispatcher_id: UUID, limit: int, offset: int, status: str | None):
        conditions = [Call.dispatcher_id == dispatcher_id]
        if status is not None:
            conditions.append(Call.status == status)
        priority = (select(TriageDecision.priority).where(TriageDecision.call_id == Call.id)
                    .order_by(TriageDecision.call_revision.desc()).limit(1).correlate(Call).scalar_subquery())
        total = await self.session.scalar(select(func.count()).select_from(Call).where(*conditions))
        rows = await self.session.execute(select(Call, priority).where(*conditions)
                                          .order_by(Call.started_at.desc(), Call.id.desc()).limit(limit).offset(offset))
        return rows.all(), int(total or 0)

    async def transcript(self, call_id: UUID):
        return (await self.session.scalars(select(TranscriptSegment).where(TranscriptSegment.call_id == call_id)
                                          .order_by(TranscriptSegment.start_ms, TranscriptSegment.id))).all()

    async def facts(self, call_id: UUID):
        return (await self.session.scalars(select(CallFact).where(CallFact.call_id == call_id).order_by(CallFact.code))).all()

    async def assessment(self, call_id: UUID, revision: int):
        return await self.session.scalar(select(TriageAssessment).where(TriageAssessment.call_id == call_id,
                                                                        TriageAssessment.revision == revision))

    async def decision(self, call_id: UUID):
        return await self.session.scalar(select(TriageDecision).where(TriageDecision.call_id == call_id)
                                         .order_by(TriageDecision.call_revision.desc()).limit(1))

    async def save_fact(self, call_id: UUID, code: str, *, status: str, value, unit: str | None) -> None:
        row = await self.session.get(CallFact, (call_id, code))
        if row is None:
            row = CallFact(call_id=call_id, code=code)
            self.session.add(row)
        row.status = status
        row.value = value
        row.unit = unit
        row.source = "dispatcher"
        # A manually confirmed fact does not inherit unverified AI evidence.
        row.evidence_segment_ids = []
        await self.session.flush()

    async def add_decision(self, decision: TriageDecision) -> None:
        self.session.add(decision)
        await self.session.flush()

    async def card(self, call_id: UUID) -> CallCard | None:
        return await self.session.get(CallCard, call_id)

    async def add_card(self, card: CallCard) -> None:
        self.session.add(card)
        await self.session.flush()
