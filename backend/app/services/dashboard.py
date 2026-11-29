from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.errors import AppError
from backend.app.models import Alert as AlertRow, AuditLog, DepartmentAggregate, User
from backend.app.repositories.dashboard import DashboardRepository
from backend.app.schemas.models import Alert, AlertPage, Dashboard, DepartmentPoint, DepartmentSummary
from backend.app.services.aggregates import bucket_time, episode_start, summarize


class DashboardService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.repo = DashboardRepository(session)

    @asynccontextmanager
    async def supervisor(self, user_id: UUID, *, write=False):
        try:
            user = await self.session.scalar(select(User).where(User.id == user_id)
                .with_for_update(read=True).execution_options(populate_existing=True))
            if user is None or not user.is_active:
                raise AppError(401, "AUTH_REQUIRED", "Требуется авторизация")
            if user.role != "supervisor":
                raise AppError(403, "FORBIDDEN", "Недостаточно прав")
            department = await self.repo.department(user.department_id, lock=write)
            if department is None:
                raise AppError(404, "NOT_FOUND", "Подразделение не найдено")
            yield user, department
            await self.session.commit()
        except BaseException:
            await self.session.rollback()
            raise

    async def dashboard(self, user_id: UUID) -> Dashboard:
        async with self.supervisor(user_id) as (_, department):
            now = datetime.now(UTC)
            rows = await self.repo.history(department.id, now - timedelta(hours=12))
            latest = rows[-1] if rows else None
            summary = (DepartmentSummary.model_validate(latest, from_attributes=True) if latest else
                       summarize(department.id, bucket_time(now), [], 0))
            return Dashboard(revision=department.dashboard_revision, summary=summary,
                history=[DepartmentPoint.model_validate(row, from_attributes=True) for row in rows],
                alerts=[Alert.model_validate(row, from_attributes=True) for row in await self.repo.alerts(department.id)])

    async def demo_roster(self, user_id: UUID):
        from backend.app.services.demo_roster import DEMO_DEPARTMENT, DEMO_SUPERVISOR, load_demo_roster

        async with self.supervisor(user_id) as (user, department):
            if department.name != DEMO_DEPARTMENT or user.login != DEMO_SUPERVISOR:
                return None
            return await load_demo_roster(self.session, department.id)

    async def alerts(self, user_id: UUID) -> AlertPage:
        async with self.supervisor(user_id) as (_, department):
            return AlertPage(items=[Alert.model_validate(row, from_attributes=True) for row in await self.repo.alerts(department.id)])

    async def acknowledge(self, user_id: UUID, alert_id: UUID) -> Alert:
        async with self.supervisor(user_id, write=True) as (user, department):
            row = await self.repo.alert(department.id, alert_id)
            if row is None:
                raise AppError(404, "NOT_FOUND", "Оповещение не найдено")
            if row.status == "new":
                row.status = "acknowledged"
                row.acknowledged_at = max(datetime.now(UTC), row.created_at)
                row.acknowledged_by = user.id
                department.dashboard_revision += 1
                self.session.add(AuditLog(actor_id=user.id, department_id=department.id,
                                          target_id=row.id, action="alert.acknowledged"))
            return Alert.model_validate(row, from_attributes=True)

    async def publish_bucket(self, department_id: UUID, now: datetime) -> bool:
        """Internal scheduler only. Fixed bucket insert and alert are atomic."""
        at = bucket_time(now)
        try:
            department = await self.repo.department(department_id, lock=True)
            if department is None:
                await self.session.rollback()
                return False
            latest = await self.repo.latest(department_id)
            if latest and latest.measured_at >= at:
                await self.session.commit()
                return False
            observations, calls = await self.repo.observations(department_id, at)
            summary = summarize(department_id, at, observations, calls, latest.active_dispatchers if latest else None)
            self.session.add(DepartmentAggregate(**summary.model_dump()))
            if not summary.suppressed:
                episode = episode_start(summary, await self.repo.previous(department_id, at))
                if episode is not None and await self.repo.episode(department_id, episode) is None:
                    self.session.add(AlertRow(department_id=department_id, episode_started_at=episode,
                        kind="department_overload", status="new", created_at=now,
                        message="Учебный групповой сигнал: проверьте распределение нагрузки"))
            department.dashboard_revision += 1
            await self.session.commit()
            return True
        except BaseException:
            await self.session.rollback()
            raise
