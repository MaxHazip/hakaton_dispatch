"""Shared per-dispatcher transaction lock for shifts, calls and future writers."""
from contextlib import asynccontextmanager
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.errors import AppError
from backend.app.models import AuditLog, User


class DispatchRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    @asynccontextmanager
    async def transaction(self, dispatcher_id: UUID, *, write: bool = True):
        # Authentication already performed a SELECT, so the session may have
        # autobegun a transaction. Do not call session.begin() again.
        try:
            user = await self.session.scalar(
                select(User).where(User.id == dispatcher_id)
                .with_for_update(read=not write)
                .execution_options(populate_existing=True)
            )
            if user is None or not user.is_active:
                raise AppError(401, "AUTH_REQUIRED", "Требуется авторизация")
            if user.role != "dispatcher":
                raise AppError(403, "FORBIDDEN", "Недостаточно прав")
            yield user
            await self.session.commit()
        except BaseException:
            await self.session.rollback()
            raise

    def audit(self, user: User, action: str, target_id: UUID, *, call_id: UUID | None = None,
              reason: str | None = None, fact_code: str | None = None, revision_before: int | None = None,
              revision_after: int | None = None) -> None:
        self.session.add(AuditLog(actor_id=user.id, department_id=user.department_id, action=action,
                                  target_id=target_id, call_id=call_id, reason=reason, fact_code=fact_code,
                                  revision_before=revision_before, revision_after=revision_after))
