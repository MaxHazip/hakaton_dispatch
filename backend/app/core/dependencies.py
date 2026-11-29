from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.database import get_session
from backend.app.core.errors import AppError
from backend.app.models import User
from backend.app.repositories.users import UserRepository
from backend.app.repositories.calls import CallRepository
from backend.app.repositories.dispatch import DispatchRepository
from backend.app.repositories.shifts import ShiftRepository
from backend.app.schemas.models import Role
from backend.app.services.auth import AuthService
from backend.app.services.calls import CallService
from backend.app.services.shifts import ShiftService
from backend.app.repositories.stress import StressRepository
from backend.app.services.stress import StressService
from backend.app.services.dashboard import DashboardService

SessionDep = Annotated[AsyncSession, Depends(get_session)]
bearer = HTTPBearer(auto_error=False)


def get_auth_service(session: SessionDep) -> AuthService:
    return AuthService(UserRepository(session))


AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    service: AuthServiceDep,
) -> User:
    if credentials is None:
        raise AppError(401, "AUTH_REQUIRED", "Требуется авторизация")
    return await service.authenticate(credentials.credentials)


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_roles(*roles: Role):
    async def check(user: CurrentUser) -> User:
        if user.role not in roles:
            raise AppError(403, "FORBIDDEN", "Недостаточно прав")
        return user
    return check


DispatcherUser = Annotated[User, Depends(require_roles("dispatcher"))]
SupervisorUser = Annotated[User, Depends(require_roles("supervisor"))]


def get_shift_service(session: SessionDep) -> ShiftService:
    return ShiftService(DispatchRepository(session), ShiftRepository(session), CallRepository(session))


def get_call_service(session: SessionDep) -> CallService:
    return CallService(DispatchRepository(session), ShiftRepository(session), CallRepository(session))


ShiftServiceDep = Annotated[ShiftService, Depends(get_shift_service)]
CallServiceDep = Annotated[CallService, Depends(get_call_service)]


def get_stress_service(session: SessionDep) -> StressService:
    return StressService(DispatchRepository(session), ShiftRepository(session), StressRepository(session))


def get_dashboard_service(session: SessionDep) -> DashboardService:
    return DashboardService(session)


StressServiceDep = Annotated[StressService, Depends(get_stress_service)]
DashboardServiceDep = Annotated[DashboardService, Depends(get_dashboard_service)]
