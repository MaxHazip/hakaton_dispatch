from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.models import Call, StressAssessment, TriageDecision
from backend.app.schemas.models import Workload


class StressRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def latest(self, dispatcher_id: UUID, shift_id: UUID):
        return await self.session.scalar(select(StressAssessment).where(
            StressAssessment.dispatcher_id == dispatcher_id, StressAssessment.shift_id == shift_id
        ).order_by(StressAssessment.measured_at.desc(), StressAssessment.revision.desc()).limit(1))

    async def history(self, dispatcher_id: UUID, shift_id: UUID):
        return (await self.session.scalars(select(StressAssessment).where(
            StressAssessment.dispatcher_id == dispatcher_id, StressAssessment.shift_id == shift_id
        ).order_by(StressAssessment.measured_at, StressAssessment.revision))).all()

    async def active_demo_call(self, dispatcher_id: UUID, shift_id: UUID):
        return await self.session.scalar(select(Call.id).where(
            Call.dispatcher_id == dispatcher_id, Call.shift_id == shift_id,
            Call.status == "active", Call.source == "demo_replay", Call.speech_status.in_(["open", "draining"])))

    async def workload(self, dispatcher_id: UUID, shift, now: datetime) -> Workload:
        last_hour = [Call.dispatcher_id == dispatcher_id, Call.started_at > now - timedelta(hours=1), Call.started_at <= now]
        priority = (select(TriageDecision.priority).where(TriageDecision.call_id == Call.id)
                    .order_by(TriageDecision.call_revision.desc()).limit(1).correlate(Call).scalar_subquery())
        async def count(*conditions):
            return int(await self.session.scalar(select(func.count(Call.id)).where(*conditions)) or 0)
        active = await self.session.scalar(select(Call).where(Call.dispatcher_id == dispatcher_id,
            Call.shift_id == shift.id, Call.status == "active"))
        return Workload(shift_id=shift.id, measured_at=now, shift_elapsed_seconds=max(0, int((now-shift.started_at).total_seconds())),
            calls_last_60m=await count(*last_hour), calls_this_shift=await count(Call.shift_id == shift.id, Call.started_at <= now),
            active_call_seconds=max(0, int((now-active.started_at).total_seconds())) if active else 0,
            high_priority_calls_last_60m=await count(*last_hour, priority == "red"))

    def add(self, row: StressAssessment) -> None:
        self.session.add(row)
