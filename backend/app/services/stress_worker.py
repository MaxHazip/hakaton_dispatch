"""Opt-in synthetic demonstration worker; no audio or caller data is retained."""
import asyncio
import logging
from dataclasses import dataclass
from time import monotonic
from uuid import UUID

from backend.app.ai.ports import StressPort
from backend.app.core.database import async_session_maker
from backend.app.repositories.dispatch import DispatchRepository
from backend.app.repositories.shifts import ShiftRepository
from backend.app.repositories.stress import StressRepository
from backend.app.schemas.models import AcousticFeatures
from backend.app.services.stress import StressService

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Sample:
    shift_id: UUID
    call_id: UUID
    features: AcousticFeatures
    received_at: float


class DemoAcoustics:
    """One recent adapter-provided feature window per explicitly enabled tester."""
    def __init__(self, dispatcher_ids, ttl=90, clock=monotonic):
        self.allowed = frozenset(dispatcher_ids)
        self.ttl, self.clock = ttl, clock
        self.samples: dict[UUID, Sample] = {}

    def publish(self, dispatcher_id, shift_id, call_id, features):
        if dispatcher_id not in self.allowed:
            return
        features = AcousticFeatures.model_validate(features.model_dump())
        if features.window_end_ms > 720000:
            return
        previous = self.samples.get(dispatcher_id)
        if previous and previous.call_id == call_id and previous.features.window_end_ms >= features.window_end_ms:
            return
        self.samples[dispatcher_id] = Sample(shift_id, call_id, features, self.clock())

    def get(self, dispatcher_id, shift_id, call_id):
        sample = self.samples.get(dispatcher_id)
        if sample is None:
            return None
        if self.clock() - sample.received_at >= self.ttl:
            self.samples.pop(dispatcher_id, None)
            return None
        if sample.shift_id != shift_id or sample.call_id != call_id:
            return None
        return sample.features.model_copy(deep=True)

    def discard(self, dispatcher_id, call_id):
        sample = self.samples.get(dispatcher_id)
        if sample and sample.call_id == call_id:
            self.samples.pop(dispatcher_id, None)

    def prune(self):
        now = self.clock()
        for dispatcher_id, sample in list(self.samples.items()):
            if now - sample.received_at >= self.ttl:
                self.samples.pop(dispatcher_id, None)


async def measure_once(port: StressPort, cache: DemoAcoustics):
    cache.prune()
    for dispatcher_id in sorted(cache.allowed):
        try:
            async with async_session_maker() as session:
                service = StressService(DispatchRepository(session), ShiftRepository(session), StressRepository(session))
                await service.measure(dispatcher_id, port, acoustics=cache)
        except Exception as exc:
            # Isolation between demo participants; never log scores, identifiers or audio.
            logger.warning("Demo workload measurement failed: %s", type(exc).__name__)


async def measurement_loop(port: StressPort, cache: DemoAcoustics, interval: int):
    while True:
        await measure_once(port, cache)
        await asyncio.sleep(interval)
