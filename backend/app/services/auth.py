from starlette.concurrency import run_in_threadpool

from backend.app.core.errors import AppError
from backend.app.core.security import DUMMY_PASSWORD_HASH, create_access_token, decode_access_token, verify_password
from backend.app.models import User
from backend.app.repositories.users import UserRepository
from backend.app.schemas.models import LoginRequest, LoginResponse, User as UserDTO


def public_user(user: User) -> UserDTO:
    return UserDTO(id=user.id, display_name=user.display_name, role=user.role, department_id=user.department_id)


class AuthService:
    def __init__(self, users: UserRepository):
        self.users = users

    async def login(self, request: LoginRequest) -> LoginResponse:
        user = await self.users.get_by_login(request.login)
        password_hash = user.password_hash if user else DUMMY_PASSWORD_HASH
        valid = await run_in_threadpool(verify_password, request.password, password_hash)
        if not user or not valid or not user.is_active:
            raise AppError(401, "INVALID_CREDENTIALS", "Неверный логин или пароль")
        token, expires_in = create_access_token(user.id)
        return LoginResponse(access_token=token, expires_in=expires_in, user=public_user(user))

    async def authenticate(self, token: str) -> User:
        user_id = decode_access_token(token)
        user = await self.users.get_by_id(user_id)
        if user is None or not user.is_active:
            raise AppError(401, "AUTH_REQUIRED", "Требуется авторизация")
        return user
