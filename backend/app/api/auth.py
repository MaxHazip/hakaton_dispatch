from fastapi import APIRouter, Response

from backend.app.core.dependencies import AuthServiceDep, CurrentUser
from backend.app.schemas.models import ErrorResponse, LoginRequest, LoginResponse, User
from backend.app.services.auth import public_user

router = APIRouter(prefix="/api/v1", tags=["Auth"])
errors = {401: {"model": ErrorResponse}, 422: {"model": ErrorResponse}, 503: {"model": ErrorResponse}}


@router.post("/auth/login", response_model=LoginResponse, responses=errors)
async def login(body: LoginRequest, service: AuthServiceDep, response: Response) -> LoginResponse:
    response.headers["Cache-Control"] = "no-store"
    return await service.login(body)


@router.get("/users/me", response_model=User, responses={401: errors[401], 503: errors[503]})
async def me(user: CurrentUser, response: Response) -> User:
    response.headers["Cache-Control"] = "no-store"
    return public_user(user)
