"""Shared REST error formatting for the v1 contract."""
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException

from backend.app.schemas.models import ErrorBody, ErrorItem, ErrorResponse


class AppError(Exception):
    def __init__(self, status_code: int, code: str, message: str, *, retryable: bool = False,
                 details: list[ErrorItem] | None = None):
        self.status_code = status_code
        self.code = code
        self.message = message
        self.retryable = retryable
        self.details = details or []
        super().__init__(code)


def error_response(status: int, code: str, message: str, *, retryable: bool = False,
                   details: list[ErrorItem] | None = None, headers: dict[str, str] | None = None) -> JSONResponse:
    body = ErrorResponse(error=ErrorBody(code=code, message=message, retryable=retryable, details=details or []))
    response_headers = dict(headers or {})
    response_headers.setdefault("Cache-Control", "no-store")
    if status == 401:
        response_headers.setdefault("WWW-Authenticate", "Bearer")
    return JSONResponse(status_code=status, content=body.model_dump(mode="json"), headers=response_headers)


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def app_error(_request: Request, exc: AppError):
        return error_response(exc.status_code, exc.code, exc.message, retryable=exc.retryable, details=exc.details)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_request: Request, exc: RequestValidationError):
        details = [ErrorItem(path=".".join(str(part) for part in e["loc"] if part != "body") or "body",
                             message="Некорректное значение") for e in exc.errors()]
        return error_response(422, "VALIDATION_ERROR", "Некорректные данные запроса", details=details)

    @app.exception_handler(HTTPException)
    async def http_error(_request: Request, exc: HTTPException):
        code, message = {
            400: ("BAD_REQUEST", "Некорректный запрос"),
            401: ("AUTH_REQUIRED", "Требуется авторизация"),
            403: ("FORBIDDEN", "Недостаточно прав"),
            404: ("NOT_FOUND", "Ресурс не найден"),
            405: ("METHOD_NOT_ALLOWED", "Метод недоступен"),
            429: ("RATE_LIMITED", "Слишком много запросов"),
            503: ("SERVICE_UNAVAILABLE", "Сервис временно недоступен"),
        }.get(exc.status_code, ("HTTP_ERROR", "Не удалось выполнить запрос"))
        return error_response(exc.status_code, code, message, retryable=exc.status_code in (429, 503), headers=exc.headers)

    @app.exception_handler(SQLAlchemyError)
    @app.exception_handler(OSError)
    @app.exception_handler(TimeoutError)
    async def database_error(_request: Request, _exc: Exception):
        return error_response(503, "SERVICE_UNAVAILABLE", "База данных временно недоступна", retryable=True)
