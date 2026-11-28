import asyncio
import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text


@pytest.fixture
def backend_modules(monkeypatch):
    if os.getenv("RUN_DB_TESTS") != "1":
        monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://test:test@127.0.0.1:5432/test")
        monkeypatch.setenv("SECRET_KEY", "unit-test-only-not-for-production-1234")
        monkeypatch.setenv("ACCESS_TOKEN_EXPIRE_MINUTES", "60")

    from backend.app import main
    from backend.app.core import database

    return main, database


def test_liveness(backend_modules):
    main, _ = backend_modules
    with TestClient(main.app) as client:
        response = client.get("/health")
        assert response.status_code == 200
        assert response.json() == {"status": "ok"}
        assert client.get("/docs").status_code == 200


def test_database_readiness_success(backend_modules, monkeypatch):
    main, database = backend_modules

    async def connected():
        pass

    monkeypatch.setattr(database, "check_connection", connected)
    with TestClient(main.app) as client:
        response = client.get("/health/db")
        assert response.status_code == 200
        assert response.json() == {"status": "ok"}


def test_database_readiness_failure(backend_modules, monkeypatch):
    main, database = backend_modules

    async def unavailable():
        raise OSError("database unavailable")

    monkeypatch.setattr(database, "check_connection", unavailable)
    with TestClient(main.app) as client:
        response = client.get("/health/db")
        assert response.status_code == 503
        assert response.json() == {"status": "unavailable"}


@pytest.mark.skipif(os.getenv("RUN_DB_TESTS") != "1", reason="Requires local PostgreSQL")
def test_real_postgres(backend_modules):
    main, database = backend_modules

    async def check():
        try:
            assert await main.database_health() == {"status": "ok"}
            async for session in database.get_session():
                assert await session.scalar(text("SELECT 1")) == 1
        finally:
            await database.engine.dispose()

    asyncio.run(check())
