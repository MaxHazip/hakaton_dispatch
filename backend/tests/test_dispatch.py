import asyncio
import os
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.dialects.postgresql import dialect


@pytest.fixture
def dispatch_context(monkeypatch):
    if os.getenv("RUN_DB_TESTS") != "1":
        monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://test:test@127.0.0.1:5432/test")
        monkeypatch.setenv("SECRET_KEY", "unit-test-only-not-for-production-1234")
        monkeypatch.setenv("ACCESS_TOKEN_EXPIRE_MINUTES", "60")
    from backend.app import main
    from backend.app.core import dependencies, security
    from backend.app.models import User, CallFact
    from backend.app.services.auth import AuthService
    from backend.app.services.calls import CallService
    from backend.app.services.shifts import ShiftService

    monkeypatch.setattr(security.settings, "SECRET_KEY", "unit-test-only-not-for-production-1234")
    department = uuid4()
    users = [User(id=uuid4(), department_id=department, role=role, is_active=True, stress_revision=0,
                  login=f"demo{i}", display_name=f"Demo {i}")
             for i, role in enumerate(("dispatcher", "dispatcher", "supervisor"))]
    users_by_id = {u.id: u for u in users}

    class FakeUsers:
        async def get_by_id(self, user_id):
            return users_by_id.get(user_id)

    class FakeDispatch:
        def __init__(self):
            self.audits = []
            self.lock = asyncio.Lock()

        @asynccontextmanager
        async def transaction(self, dispatcher_id, *, write=True):
            async with self.lock:
                yield users_by_id[dispatcher_id]

        def audit(self, user, action, target_id, **kwargs):
            self.audits.append((user.id, action, target_id, kwargs))

    class FakeShifts:
        def __init__(self):
            self.rows = {}

        async def current(self, dispatcher_id):
            return next((r for r in self.rows.values() if r.dispatcher_id == dispatcher_id and r.ended_at is None), None)

        async def owned(self, dispatcher_id, shift_id):
            row = self.rows.get(shift_id)
            return row if row is not None and row.dispatcher_id == dispatcher_id else None

        async def add(self, shift):
            shift.id = uuid4()
            self.rows[shift.id] = shift

    class FakeCalls:
        def __init__(self):
            self.rows = {}
            self.fact_rows = {}
            self.decisions = {}
            self.cards = {}

        async def active(self, dispatcher_id):
            return next((r for r in self.rows.values() if r.dispatcher_id == dispatcher_id and r.status == "active"), None)

        async def owned(self, dispatcher_id, call_id):
            row = self.rows.get(call_id)
            return row if row is not None and row.dispatcher_id == dispatcher_id else None

        async def add(self, call):
            call.id = uuid4()
            self.rows[call.id] = call

        async def page(self, dispatcher_id, limit, offset, status):
            rows = sorted((r for r in self.rows.values() if r.dispatcher_id == dispatcher_id and
                           (status is None or r.status == status)), key=lambda r: (r.started_at, r.id), reverse=True)
            return [(row, self.decisions[row.id][-1].priority if self.decisions.get(row.id) else None)
                    for row in rows[offset:offset+limit]], len(rows)

        async def transcript(self, _call_id):
            return []

        async def facts(self, call_id):
            return sorted((row for (cid, _), row in self.fact_rows.items() if cid == call_id), key=lambda row: row.code)

        async def save_fact(self, call_id, code, *, status, value, unit):
            self.fact_rows[(call_id, code)] = CallFact(call_id=call_id, code=code, status=status, value=value,
                                                       unit=unit, source="dispatcher", evidence_segment_ids=[])

        async def assessment(self, _call_id, _revision):
            return None

        async def decision(self, call_id):
            rows = self.decisions.get(call_id, [])
            return rows[-1] if rows else None

        async def add_decision(self, decision):
            self.decisions.setdefault(decision.call_id, []).append(decision)

        async def card(self, call_id):
            return self.cards.get(call_id)

        async def add_card(self, card):
            assert card.call_id not in self.cards
            self.cards[card.call_id] = card

    dispatch, shifts, calls = FakeDispatch(), FakeShifts(), FakeCalls()
    overrides = {
        dependencies.get_auth_service: lambda: AuthService(FakeUsers()),
        dependencies.get_shift_service: lambda: ShiftService(dispatch, shifts, calls),
        dependencies.get_call_service: lambda: CallService(dispatch, shifts, calls),
    }
    main.app.dependency_overrides.update(overrides)
    headers = [{"Authorization": f"Bearer {security.create_access_token(u.id)[0]}"} for u in users]
    try:
        with TestClient(main.app) as client:
            yield client, headers, users, dispatch
    finally:
        for key in overrides:
            main.app.dependency_overrides.pop(key, None)


def error(response, status, code):
    assert response.status_code == status, response.text
    assert response.json()["error"]["code"] == code


def test_shift_start_end_and_duplicate(dispatch_context):
    client, (owner, _, _), users, dispatch = dispatch_context
    assert client.get("/api/v1/shifts/current", headers=owner).json() is None
    started = client.post("/api/v1/shifts/start", headers=owner)
    assert started.status_code == 201
    shift = started.json()
    assert shift["dispatcher_id"] == str(users[0].id) and shift["ended_at"] is None
    assert client.get("/api/v1/shifts/current", headers=owner).json() == shift
    error(client.post("/api/v1/shifts/start", headers=owner), 409, "SHIFT_ACTIVE")
    ended = client.post("/api/v1/shifts/end", headers=owner, json={"shift_id": shift["id"]})
    assert ended.status_code == 200 and ended.json()["ended_at"] is not None
    error(client.post("/api/v1/shifts/end", headers=owner, json={"shift_id": shift["id"]}), 409, "SHIFT_REQUIRED")
    assert client.get("/api/v1/shifts/current", headers=owner).json() is None
    assert [a[1] for a in dispatch.audits] == ["shift.started", "shift.ended"]
    assert users[0].stress_revision == 2


def test_manual_call_lifecycle_and_shift_guard(dispatch_context):
    client, (owner, _, _), _, dispatch = dispatch_context
    error(client.post("/api/v1/calls", headers=owner, json={"source": "manual"}), 409, "SHIFT_REQUIRED")
    shift = client.post("/api/v1/shifts/start", headers=owner).json()
    response = client.post("/api/v1/calls", headers=owner, json={"source": "manual"})
    assert response.status_code == 201, response.text
    detail = response.json()
    assert detail["speech_status"] == "complete" and detail["revision"] == 0
    assert detail["call"]["confirmed_priority"] is None and detail["suggestion"]["priority"] is None
    assert detail["call"]["shift_id"] == shift["id"]
    call_id = detail["call"]["id"]
    error(client.post("/api/v1/calls", headers=owner, json={"source": "manual"}), 409, "CALL_ACTIVE")
    error(client.post("/api/v1/shifts/end", headers=owner, json={"shift_id": shift["id"]}), 409, "CALL_ACTIVE")
    assert client.get(f"/api/v1/calls/{call_id}", headers=owner).json() == detail
    path = f"/api/v1/calls/{call_id}/cancel"
    error(client.post(path, headers=owner, json={"expected_revision": 1, "reason": "Тест"}), 409, "REVISION_CONFLICT")
    cancelled = client.post(path, headers=owner, json={"expected_revision": 0, "reason": "Учебная отмена"})
    assert cancelled.status_code == 200 and cancelled.json()["call"]["status"] == "cancelled"
    assert cancelled.json()["revision"] == 1 and cancelled.json()["call"]["ended_at"] is not None
    error(client.post(path, headers=owner, json={"expected_revision": 1, "reason": "Тест"}), 409, "CALL_NOT_ACTIVE")
    assert client.post("/api/v1/shifts/end", headers=owner, json={"shift_id": shift["id"]}).status_code == 200
    assert [a[1] for a in dispatch.audits] == ["shift.started", "call.created", "call.cancelled", "shift.ended"]


def test_ownership_roles_and_pagination(dispatch_context):
    client, (owner, other, supervisor), _, _ = dispatch_context
    error(client.get("/api/v1/shifts/current"), 401, "AUTH_REQUIRED")
    error(client.post("/api/v1/shifts/start", headers=supervisor), 403, "FORBIDDEN")
    error(client.get("/api/v1/calls", headers=supervisor), 403, "FORBIDDEN")
    shift = client.post("/api/v1/shifts/start", headers=owner).json()
    detail = client.post("/api/v1/calls", headers=owner, json={"source": "dual_channel"}).json()
    call_id = detail["call"]["id"]
    assert detail["speech_status"] == "open"
    error(client.post("/api/v1/shifts/end", headers=other, json={"shift_id": shift["id"]}), 404, "NOT_FOUND")
    error(client.get(f"/api/v1/calls/{call_id}", headers=other), 404, "NOT_FOUND")
    error(client.post(f"/api/v1/calls/{call_id}/cancel", headers=other,
                      json={"expected_revision": 0, "reason": "Тест"}), 404, "NOT_FOUND")
    assert client.get("/api/v1/calls", headers=other).json()["total"] == 0
    assert client.get("/api/v1/calls?limit=1&offset=0&status=active", headers=owner).json()["total"] == 1
    assert client.get("/api/v1/calls?limit=1&offset=1", headers=owner).json()["items"] == []
    error(client.get("/api/v1/calls?limit=0", headers=owner), 422, "VALIDATION_ERROR")
    cancelled = client.post(f"/api/v1/calls/{call_id}/cancel", headers=owner,
                            json={"expected_revision": 0, "reason": "Учебная отмена"})
    assert cancelled.json()["speech_status"] == "failed"


def test_dispatch_transaction_commits_and_rolls_back(dispatch_context):
    from backend.app.core.errors import AppError
    from backend.app.repositories.dispatch import DispatchRepository
    _, _, users, _ = dispatch_context
    session = MagicMock()
    session.scalar = AsyncMock(return_value=users[0])
    session.commit = AsyncMock()
    session.rollback = AsyncMock()
    repository = DispatchRepository(session)

    async def run():
        async with repository.transaction(users[0].id):
            pass
        with pytest.raises(AppError):
            async with repository.transaction(users[0].id):
                raise AppError(409, "SHIFT_ACTIVE", "Тест")
        async with repository.transaction(users[0].id, write=False):
            pass

    asyncio.run(run())
    assert session.commit.await_count == 2
    assert session.rollback.await_count == 1
    assert "FOR UPDATE" in str(session.scalar.await_args_list[0].args[0].compile(dialect=dialect()))
    assert "FOR SHARE" in str(session.scalar.await_args_list[2].args[0].compile(dialect=dialect()))


def test_manual_card_complete_and_immutable(dispatch_context):
    client, (owner, other, supervisor), _, dispatch = dispatch_context
    shift = client.post("/api/v1/shifts/start", headers=owner).json()
    created = client.post("/api/v1/calls", json={"source": "manual"}, headers=owner).json()
    path = f"/api/v1/calls/{created['call']['id']}"
    error(client.get(path + "/card", headers=owner), 404, "NOT_FOUND")
    error(client.post(path + "/finish", json={"expected_revision": 0, "manual_override_reason": "Учебный тест"},
                      headers=owner), 409, "DECISION_REQUIRED")
    contact = {"location": "Учебный адрес", "callback_phone": None}
    result = client.patch(path + "/contact", headers=owner, json={"expected_revision": 0, "contact": contact})
    assert result.status_code == 200 and result.json()["contact"] == contact
    fact = {"expected_revision": 1, "status": "known", "value": False, "reason": "Учебный ввод"}
    edited = client.patch(path + "/facts/chest_pain", headers=owner, json=fact)
    assert edited.status_code == 200 and edited.json()["analysis_input_revision"] == 1
    assert edited.json()["facts"][0]["value"] is False
    assert edited.json()["facts"][0]["source"] == "dispatcher"
    assert edited.json()["suggestion"]["priority"] is None
    decision = {"expected_revision": 2, "reviewed_analysis_revision": 0, "priority": "yellow", "reason": "Учебное ручное решение"}
    confirmed = client.patch(path + "/triage", headers=owner, json=decision)
    assert confirmed.status_code == 200 and confirmed.json()["call"]["confirmed_priority"] == "yellow"
    error(client.post(path + "/finish", headers=owner, json={"expected_revision": 3}), 409, "MISSING_REQUIRED_FIELDS")
    finished = client.post(path + "/finish", headers=owner,
                           json={"expected_revision": 3, "manual_override_reason": "Учебный ручной режим"})
    assert finished.status_code == 200, finished.text
    card = finished.json()
    assert card["priority"] == "yellow" and card["protocol_notes"] == []
    assert card["facts"][0]["value"] is False and "callback_phone" in card["missing_fact_codes"]
    assert client.get(path + "/card", headers=owner).json() == card
    assert client.get(path, headers=owner).json()["call"]["status"] == "completed"
    error(client.get(path + "/card", headers=other), 404, "NOT_FOUND")
    error(client.get(path + "/card", headers=supervisor), 403, "FORBIDDEN")
    error(client.patch(path + "/contact", headers=owner, json={"expected_revision": 4, "contact": {}}), 409, "CALL_NOT_ACTIVE")
    error(client.post(path + "/finish", headers=owner, json={"expected_revision": 4}), 409, "CALL_NOT_ACTIVE")
    assert client.get(path + "/card", headers=owner).json() == card
    assert client.post("/api/v1/shifts/end", headers=owner, json={"shift_id": shift["id"]}).status_code == 200
    assert [a[1] for a in dispatch.audits] == ["shift.started", "call.created", "call.contact_edited", "call.fact_edited",
                                                "call.decision_recorded", "call.finished", "shift.ended"]


def test_stale_decision_and_fact_validation(dispatch_context):
    client, (owner, other, _), _, _ = dispatch_context
    client.post("/api/v1/shifts/start", headers=owner)
    detail = client.post("/api/v1/calls", headers=owner, json={"source": "manual"}).json()
    path = f"/api/v1/calls/{detail['call']['id']}"
    body = {"expected_revision": 0, "status": "known", "value": True, "reason": "Учебный ввод"}
    error(client.patch(path + "/facts/age", headers=owner, json=body), 422, "VALIDATION_ERROR")
    error(client.patch(path + "/facts/unknown_field", headers=owner, json=body), 422, "VALIDATION_ERROR")
    error(client.patch(path + "/facts/chest_pain", headers=other, json=body), 404, "NOT_FOUND")
    decision = {"expected_revision": 0, "reviewed_analysis_revision": 1, "priority": "green", "reason": "Учебный ввод"}
    error(client.patch(path + "/triage", headers=owner, json=decision), 409, "REVISION_CONFLICT")
    decision["reviewed_analysis_revision"] = 0
    assert client.patch(path + "/triage", headers=owner, json=decision).status_code == 200
    body["expected_revision"] = 1
    assert client.patch(path + "/facts/chest_pain", headers=owner, json=body).status_code == 200
    error(client.post(path + "/finish", headers=owner, json={"expected_revision": 2, "manual_override_reason": "Демо"}), 409, "DECISION_REQUIRED")
    error(client.patch(path + "/contact", headers=owner, json={"expected_revision": 1, "contact": {}}), 409, "REVISION_CONFLICT")


def test_manual_fact_edit_schedules_current_revision_only(dispatch_context, monkeypatch):
    from backend.app import main
    from uuid import UUID
    client, (owner, _, _), users, _ = dispatch_context
    client.post("/api/v1/shifts/start", headers=owner)
    detail = client.post("/api/v1/calls", headers=owner, json={"source": "manual"}).json()
    path = f"/api/v1/calls/{detail['call']['id']}"
    scheduled = []
    class Coordinator:
        def schedule(self, dispatcher_id, call_id): scheduled.append((dispatcher_id, call_id))
    monkeypatch.setattr(main.app.state, "analysis_coordinator", Coordinator(), raising=False)
    body = {"expected_revision": detail["revision"], "status": "known", "value": 30, "reason": "Учебный ввод"}
    edited = client.patch(path + "/facts/age", headers=owner, json=body)
    assert edited.status_code == 200
    assert edited.json()["analysis_input_revision"] == 1
    assert scheduled == [(users[0].id, UUID(detail["call"]["id"]))]
    error(client.patch(path + "/facts/age", headers=owner, json=body), 409, "REVISION_CONFLICT")
    assert len(scheduled) == 1


def test_manual_edit_keeps_other_ai_facts_in_patch_and_poll(dispatch_context):
    from uuid import UUID
    from backend.app import main
    from backend.app.core.dependencies import get_call_service
    from backend.app.models import CallFact

    client, (owner, _, _), _, _ = dispatch_context
    client.post("/api/v1/shifts/start", headers=owner)
    detail = client.post("/api/v1/calls", headers=owner, json={"source": "manual"}).json()
    call_id = UUID(detail["call"]["id"])
    path = f"/api/v1/calls/{call_id}"
    repo = main.app.dependency_overrides[get_call_service]().calls
    evidence = uuid4()
    repo.rows[call_id].analyzed_transcript_revision = 0
    for code, value, unit in [("chest_pain", False, None), ("age", 23, "years")]:
        repo.fact_rows[call_id, code] = CallFact(
            call_id=call_id, code=code, status="known", value=value, unit=unit,
            source="ai", evidence_segment_ids=[evidence],
        )
    response = client.patch(path + "/facts/age", headers=owner, json={
        "expected_revision": detail["revision"], "status": "known", "value": 21, "reason": "Уточнение",
    })
    assert response.status_code == 200
    for snapshot in [response.json(), client.get(path, headers=owner).json()]:
        facts = {fact["code"]: fact for fact in snapshot["facts"]}
        assert (facts["age"]["source"], facts["age"]["value"]) == ("dispatcher", 21)
        assert facts["chest_pain"]["source"] == "ai" and facts["chest_pain"]["value"] is False
        assert facts["chest_pain"]["evidence_segment_ids"] == [str(evidence)]


def test_retry_pending_analysis_reschedules_without_editing_facts(dispatch_context, monkeypatch):
    from backend.app import main
    client, (owner, other, _), _, _ = dispatch_context
    client.post("/api/v1/shifts/start", headers=owner)
    detail = client.post("/api/v1/calls", headers=owner, json={"source": "manual"}).json()
    path = f"/api/v1/calls/{detail['call']['id']}"
    scheduled = []
    class Coordinator:
        def schedule(self, user_id, call_id):
            scheduled.append((user_id, call_id))
            return True
    monkeypatch.setattr(main.app.state, "analysis_coordinator", Coordinator(), raising=False)
    retry = path + "/analysis/retry"
    error(client.post(retry, headers=owner, json={"expected_revision": 0}), 409, "ANALYSIS_INPUT_REQUIRED")
    edited = client.patch(path + "/facts/age", headers=owner, json={"expected_revision": 0, "status": "known", "value": 30, "reason": "Учебный ввод"}).json()
    assert edited["revision"] == 1
    error(client.post(retry, headers=other, json={"expected_revision": 1}), 404, "NOT_FOUND")
    retried = client.post(retry, headers=owner, json={"expected_revision": 1})
    assert retried.status_code == 200 and retried.json()["facts"] == edited["facts"]
    assert retried.json()["revision"] == 1 and len(scheduled) == 2
    error(client.post(retry, headers=owner, json={"expected_revision": 0}), 409, "REVISION_CONFLICT")


def test_open_audio_cannot_finish_even_with_override(dispatch_context):
    client, (owner, _, _), _, _ = dispatch_context
    client.post("/api/v1/shifts/start", headers=owner)
    detail = client.post("/api/v1/calls", headers=owner, json={"source": "dual_channel"}).json()
    path = f"/api/v1/calls/{detail['call']['id']}"
    response = client.patch(path + "/triage", headers=owner, json={"expected_revision": 0, "reviewed_analysis_revision": 0,
                                                                     "priority": "green", "reason": "Учебный тест"})
    assert response.status_code == 200
    error(client.post(path + "/finish", headers=owner, json={"expected_revision": 1, "manual_override_reason": "Демо"}), 409, "AUDIO_NOT_DRAINED")
