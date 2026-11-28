import asyncio
import os
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest

from backend.app.schemas.models import AcousticFeatures, SpeechBatch, AcousticUpdate, StressInput, StressResult, Workload


@pytest.fixture
def worker(monkeypatch):
    if os.getenv("RUN_DB_TESTS") != "1":
        monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://test:test@127.0.0.1:5432/test")
        monkeypatch.setenv("SECRET_KEY", "unit-test-only-not-for-production-1234")
    from backend.app.services import stress_worker
    return stress_worker


def features(end=1000):
    return AcousticFeatures(window_start_ms=end-1000, window_end_ms=end, voiced_seconds=0.5, quality="good")


def test_cache_scope_expiration_and_order(worker):
    user, other, shift, call = (uuid4() for _ in range(4))
    time = [0]
    cache = worker.DemoAcoustics([user], ttl=5, clock=lambda: time[0])
    cache.publish(other, shift, call, features())
    assert cache.get(other, shift, call) is None
    cache.publish(user, shift, call, features(2000))
    time[0] = 4
    cache.publish(user, shift, call, features(1000))
    assert cache.get(user, shift, call).window_end_ms == 2000
    assert cache.get(user, uuid4(), call) is None
    assert cache.get(user, shift, uuid4()) is None
    time[0] = 5
    assert cache.get(user, shift, call) is None
    assert not cache.samples
    cache.publish(user, shift, call, features())
    cache.discard(user, uuid4())
    assert cache.get(user, shift, call) is not None
    cache.discard(user, call)
    assert cache.get(user, shift, call) is None


@pytest.mark.parametrize("failure", ["timeout", "invalid", "exception", None])
def test_measure_validates_and_isolates_adapter(worker, failure):
    from backend.app.services.stress import StressService
    user, shift = uuid4(), uuid4()
    now = datetime.now(UTC)
    data = StressInput(dispatcher_id=user, workload=Workload(shift_id=shift, measured_at=now,
        shift_elapsed_seconds=0, calls_last_60m=0, calls_this_shift=0, active_call_seconds=0,
        high_priority_calls_last_60m=0))

    class Service(StressService):
        def __init__(self): self.recorded = []
        async def build_input(self, *_): return data
        async def record(self, data, result):
            self.recorded.append((data, result))
            return True

    class Port:
        async def analyze(self, input_data):
            input_data.workload.shift_id = uuid4()
            if failure == "timeout": await asyncio.sleep(5)
            if failure == "exception": raise RuntimeError("synthetic failure")
            if failure == "invalid":
                return StressResult(status="ready", score=10, zone="green", method_version="test", quality="good")
            return StressResult(status="insufficient_data", score=None, zone="unknown", method_version="test", quality="low")

    async def scenario():
        service = Service()
        assert await service.measure(user, Port(), timeout=0.01)
        original, result = service.recorded[0]
        assert original.workload.shift_id == shift
        assert result.status == ("unavailable" if failure else "insufficient_data")
    asyncio.run(scenario())


def test_measure_builds_input_only_for_current_demo_call(worker):
    user, shift, call = uuid4(), uuid4(), uuid4()
    cache = worker.DemoAcoustics([user])
    cache.publish(user, shift, call, features())
    class Dispatch:
        @asynccontextmanager
        async def transaction(self, *_args, **_kwargs): yield None
    class Shifts:
        async def current(self, _): return SimpleNamespace(id=shift)
    class Stress:
        active = call
        async def active_demo_call(self, *_): return self.active
        async def workload(self, *_):
            return Workload(shift_id=shift, measured_at=datetime.now(UTC), shift_elapsed_seconds=0,
                calls_last_60m=0, calls_this_shift=0, active_call_seconds=0, high_priority_calls_last_60m=0)
    async def scenario():
        repo = Stress()
        service = worker.StressService(Dispatch(), Shifts(), repo)
        assert (await service.build_input(user, cache)).acoustics is not None
        repo.active = None
        assert (await service.build_input(user, cache)).acoustics is None
    asyncio.run(scenario())


def test_scheduler_continues_after_one_failure(worker, monkeypatch):
    ids = sorted([uuid4(), uuid4()])
    seen = []
    @asynccontextmanager
    async def maker(): yield object()
    class Service:
        def __init__(self, *_): pass
        async def measure(self, user, port, acoustics):
            seen.append(user)
            if user == ids[0]: raise RuntimeError("synthetic failure")
    monkeypatch.setattr(worker, "async_session_maker", maker)
    monkeypatch.setattr(worker, "StressService", Service)
    asyncio.run(worker.measure_once(object(), worker.DemoAcoustics(ids)))
    assert seen == ids


@pytest.mark.parametrize("source,expected", [("demo_replay", True), ("dual_channel", False)])
def test_speech_publishes_only_committed_demo_windows(worker, monkeypatch, source, expected):
    from backend.app.services import speech
    user, shift, call = uuid4(), uuid4(), uuid4()
    cache = worker.DemoAcoustics([user])
    row = SimpleNamespace(id=call, shift_id=shift, status="active", source=source,
                          speech_status="open", revision=0)
    @asynccontextmanager
    async def maker(): yield object()
    class Dispatch:
        def __init__(self, *_): pass
        @asynccontextmanager
        async def transaction(self, *_):
            yield object()
            assert cache.get(user, shift, call) is None
        def audit(self, *_args, **_kwargs): pass
    class Calls:
        def __init__(self, *_): pass
        async def owned(self, *_): return row
    monkeypatch.setattr(speech, "async_session_maker", maker)
    monkeypatch.setattr(speech, "DispatchRepository", Dispatch)
    monkeypatch.setattr(speech, "CallRepository", Calls)
    store = speech.SpeechStore(user, call, acoustics=cache)
    batch = SpeechBatch(call_id=call, dispatcher_acoustics=AcousticUpdate(features=features()))
    assert asyncio.run(store.transition("open", [batch]))
    assert (cache.get(user, shift, call) is not None) == expected


def test_lifespan_starts_and_cancels_opt_in_worker(worker, monkeypatch):
    from backend.app import main

    async def scenario():
        started, stopped = asyncio.Event(), asyncio.Event()
        user = uuid4()
        port = object()
        async def loop(actual_port, cache, interval):
            assert actual_port is port and cache.allowed == {user}
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                stopped.set()
        monkeypatch.setattr(main, "measurement_loop", loop)
        monkeypatch.setattr(main.settings, "DEMO_STRESS_DISPATCHER_IDS", [user])
        monkeypatch.setattr(main.settings, "DASHBOARD_AGGREGATION_ENABLED", False)
        monkeypatch.setattr(main.settings, "ASR_MODEL_PATH", None)
        monkeypatch.setattr(main.app.state, "stress_port_factory", lambda: port, raising=False)
        async with main.lifespan(main.app):
            await asyncio.wait_for(started.wait(), 1)
            assert main.app.state.demo_acoustics.allowed == {user}
        assert stopped.is_set() and main.app.state.demo_acoustics is None
    asyncio.run(scenario())
