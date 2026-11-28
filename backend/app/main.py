from contextlib import asynccontextmanager
import asyncio

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from backend.app.core import database
from backend.app.api.auth import router as auth_router
from backend.app.api.shifts import router as shifts_router
from backend.app.api.calls import router as calls_router
from backend.app.api.stress import router as stress_router
from backend.app.api.dashboard import router as dashboard_router
from backend.app.services.dashboard_worker import aggregate_loop
from backend.app.services.stress_worker import DemoAcoustics, measurement_loop
from backend.app.services.analysis import AnalysisCoordinator
from backend.app.core.errors import register_error_handlers
from backend.app.websocket.calls import router as call_stream_router
from backend.app.websocket.dashboard import router as dashboard_stream_router
from backend.app.websocket.signaling import router as signaling_router
from backend.app.core.config import settings
from backend.app.ai.local_speech import LocalWhisperRecognizer, WindowSpeechPort


@asynccontextmanager
async def lifespan(app: FastAPI):
    aggregate_task = None
    stress_task = None
    coordinator = None
    try:
        factory = getattr(app.state, "triage_port_factory", None)
        if factory is not None:
            coordinator = AnalysisCoordinator(factory())
            app.state.analysis_coordinator = coordinator
        if settings.ASR_MODEL_PATH is not None:
            recognizer = LocalWhisperRecognizer(settings.ASR_MODEL_PATH)
            app.state.speech_port_factory = lambda: WindowSpeechPort(recognizer, settings.ASR_WINDOW_MS)
        if settings.DASHBOARD_AGGREGATION_ENABLED:
            aggregate_task = asyncio.create_task(aggregate_loop())
        stress_factory = getattr(app.state, "stress_port_factory", None)
        if stress_factory is not None and settings.DEMO_STRESS_DISPATCHER_IDS:
            port = stress_factory()
            cache = DemoAcoustics(settings.DEMO_STRESS_DISPATCHER_IDS)
            app.state.demo_acoustics = cache
            stress_task = asyncio.create_task(measurement_loop(port, cache, settings.DEMO_STRESS_INTERVAL_SECONDS))
        yield
    finally:
        if stress_task is not None:
            stress_task.cancel()
            await asyncio.gather(stress_task, return_exceptions=True)
            app.state.demo_acoustics = None
        if coordinator is not None:
            await coordinator.close()
            app.state.analysis_coordinator = None
        if aggregate_task is not None:
            aggregate_task.cancel()
            await asyncio.gather(aggregate_task, return_exceptions=True)
        await database.engine.dispose()


app = FastAPI(title="Hakaton Dispatch", version="0.1.0", lifespan=lifespan)
register_error_handlers(app)
app.include_router(auth_router)
app.include_router(shifts_router)
app.include_router(calls_router)
app.include_router(stress_router)
app.include_router(dashboard_router)
app.include_router(call_stream_router)
app.include_router(dashboard_stream_router)
app.include_router(signaling_router)


@app.get("/")
async def root():
    return {"Ok": "ok"}


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/health/db")
async def database_health():
    try:
        await database.check_connection()
    except (SQLAlchemyError, OSError, TimeoutError):
        return JSONResponse(status_code=503, content={"status": "unavailable"})
    return {"status": "ok"}
