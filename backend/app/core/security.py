"""Password hashing and signed, short-lived access tokens."""
from datetime import UTC, datetime, timedelta
from uuid import UUID

import jwt
from jwt.exceptions import ExpiredSignatureError, InvalidTokenError
from pwdlib import PasswordHash
from pwdlib.exceptions import HashVerificationError, UnknownHashError

from .config import settings
from .errors import AppError

ALGORITHM = "HS256"
ISSUER = "hakaton-dispatch"
AUDIENCE = "hakaton-dispatch-api"
password_hasher = PasswordHash.recommended()


def hash_password(password: str) -> str:
    return password_hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return password_hasher.verify(password, password_hash)
    except (HashVerificationError, UnknownHashError, ValueError):
        return False


# Equalize the expensive verification path when a login does not exist.
DUMMY_PASSWORD_HASH = hash_password("not-an-account-password")


def create_access_token(user_id: UUID) -> tuple[str, int]:
    now = datetime.now(UTC)
    lifetime = timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    token = jwt.encode({"sub": str(user_id), "iat": now, "exp": now + lifetime,
                        "iss": ISSUER, "aud": AUDIENCE, "type": "access"},
                       settings.SECRET_KEY, algorithm=ALGORITHM)
    return token, int(lifetime.total_seconds())


def decode_access_token(token: str) -> UUID:
    try:
        claims = jwt.decode(token, settings.SECRET_KEY, algorithms=[ALGORITHM],
                            issuer=ISSUER, audience=AUDIENCE,
                            options={"require": ["sub", "iat", "exp", "iss", "aud", "type"]})
        if claims["type"] != "access":
            raise InvalidTokenError("Wrong token type")
        return UUID(claims["sub"])
    except ExpiredSignatureError as exc:
        raise AppError(401, "TOKEN_EXPIRED", "Срок действия токена истёк") from exc
    except (InvalidTokenError, ValueError, TypeError) as exc:
        raise AppError(401, "AUTH_REQUIRED", "Требуется авторизация") from exc
