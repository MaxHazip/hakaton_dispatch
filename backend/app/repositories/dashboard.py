from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.models import Alert, Call, Department, DepartmentAggregate, Shift, StressAssessment, User


class DashboardRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def department(self, department_id: UUID, *, lock: bool = False):
        return await self.session.scalar(select(Department).where(Department.id == department_id)
            .with_for_update(read=not lock).execution_options(populate_existing=True))

    async def history(self, department_id: UUID, since: datetime):
        return (await self.session.scalars(select(DepartmentAggregate).where(
            DepartmentAggregate.department_id == department_id, DepartmentAggregate.measured_at >= since
        ).order_by(DepartmentAggregate.measured_at))).all()

    async def previous(self, department_id: UUID, before: datetime):
        return (await self.session.scalars(select(DepartmentAggregate).where(
            DepartmentAggregate.department_id == department_id, DepartmentAggregate.measured_at < before
        ).order_by(DepartmentAggregate.measured_at.desc()))).all()

    async def latest(self, department_id: UUID):
        return await self.session.scalar(select(DepartmentAggregate).where(
            DepartmentAggregate.department_id == department_id).order_by(DepartmentAggregate.measured_at.desc()).limit(1))

    async def alerts(self, department_id: UUID):
        return (await self.session.scalars(select(Alert).where(Alert.department_id == department_id)
            .order_by(Alert.created_at.desc(), Alert.id.desc()).limit(100))).all()

    async def alert(self, department_id: UUID, alert_id: UUID):
        return await self.session.scalar(select(Alert).where(Alert.department_id == department_id, Alert.id == alert_id))

    async def episode(self, department_id: UUID, started_at: datetime):
        return await self.session.scalar(select(Alert).where(Alert.department_id == department_id,
            Alert.kind == "department_overload", Alert.episode_started_at == started_at))

    async def observations(self, department_id: UUID, at: datetime):
        """One latest stored, fresh observation per active shift; missing is unknown."""
        latest = select(StressAssessment.id).where(StressAssessment.shift_id == Shift.id,
            StressAssessment.measured_at <= at, StressAssessment.measured_at > at - timedelta(minutes=5)
        ).order_by(StressAssessment.measured_at.desc(), StressAssessment.revision.desc()).limit(1).correlate(Shift).scalar_subquery()
        count = select(func.count(Call.id)).where(Call.shift_id == Shift.id, Call.started_at <= at).correlate(Shift).scalar_subquery()
        rows = (await self.session.execute(select(StressAssessment.status, StressAssessment.zone, StressAssessment.score, count)
            .select_from(Shift).join(User, User.id == Shift.dispatcher_id)
            .outerjoin(StressAssessment, StressAssessment.id == latest)
            .where(User.department_id == department_id, User.role == "dispatcher", User.is_active.is_(True),
                   Shift.started_at <= at, or_(Shift.ended_at.is_(None), Shift.ended_at > at)))).all()
        return [(zone, score) if status == "ready" else ("unknown", None) for status, zone, score, _ in rows], sum(row[3] for row in rows)
