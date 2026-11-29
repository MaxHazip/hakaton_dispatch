from contextlib import asynccontextmanager
import asyncio
import logging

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
from backend.app.ai.speech import FasterWhisperSpeech
from backend.app.ai.triage import ScenarioCorpus, create_local_triage
from backend.app.services.database_triage import DatabaseTriage, search_catalog
from backend.app.services.script_validation import scenario_version
from backend.app.ai.stress import ExperimentalStress

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    aggregate_task = None
    stress_task = None
    coordinator = None
    recovery_task = None
    configured_speech = False
    app.state.asr_adapter = None
    app.state.asr_error = "model_not_configured"
    try:
        factory = getattr(app.state, "triage_port_factory", None)
        if factory is not None:
            coordinator = AnalysisCoordinator(factory(), timeout=settings.AI_ANALYSIS_TIMEOUT_SECONDS)
        elif settings.AI_E5_MODEL_PATH is not None:
            try:
                from backend.app.core.config import ROOT_DIR
                corpus_path = ROOT_DIR / "demo/scenarios/rag-corpus.v1.json"
                corpus = ScenarioCorpus.model_validate_json(corpus_path.read_bytes())
                local = await asyncio.to_thread(create_local_triage, corpus_path,
                    settings.AI_E5_MODEL_PATH, ollama_url=settings.AI_OLLAMA_URL, ollama_model=settings.AI_OLLAMA_MODEL,
                    ollama_timeout=max(1, settings.AI_ANALYSIS_TIMEOUT_SECONDS - 5),
                    analysis_timeout=max(2, settings.AI_ANALYSIS_TIMEOUT_SECONDS - 4), extract_only=True)
                port = DatabaseTriage(local, corpus, lambda vector: search_catalog(corpus, vector))
                versions = {s.id: scenario_version(corpus.protocol_version, s)
                            for s in corpus.scenarios if s.id in {"dizziness", "chest_pain", "breathing_complaint", "consciousness_loss_report"}}
                coordinator = AnalysisCoordinator(port, timeout=settings.AI_ANALYSIS_TIMEOUT_SECONDS,
                    corpus=corpus, allowed_versions=versions,
                    approved_priority_versions=settings.AI_APPROVED_PRIORITY_VERSIONS)
            except Exception as exc:
                logger.warning("Local triage unavailable: %s", type(exc).__name__)
        if coordinator is not None:
            app.state.analysis_coordinator = coordinator
            recovery_task = asyncio.create_task(coordinator.recovery_loop())
        if settings.ASR_MODEL_PATH is not None:
            if not settings.ASR_MODEL_PATH.is_dir():
                logger.warning("Local ASR model directory does not exist")
                app.state.asr_error = "model_directory_missing"
            else:
                speech = FasterWhisperSpeech(
                    str(settings.ASR_MODEL_PATH.resolve()),
                    device=settings.ASR_DEVICE,
                    compute_type=settings.ASR_COMPUTE_TYPE,
                    beam_size=settings.ASR_BEAM_SIZE,
                    hotwords=settings.ASR_HOTWORDS,
                    window_ms=settings.ASR_WINDOW_MS,
                    end_silence_ms=settings.ASR_END_SILENCE_MS,
                    cpu_fallback=settings.ASR_CPU_FALLBACK,
                )

                try:
                    logger.info("Loading Whisper model...")

                    await speech.warmup()

                    app.state.speech_port_factory = lambda: speech
                    app.state.asr_adapter = speech
                    app.state.asr_error = None
                    configured_speech = True

                    logger.info("Whisper model is ready on %s", speech.device)

                except Exception as exc:
                    app.state.asr_error = "model_initialization_failed"
                    logger.exception(
                        "Whisper warmup failed: %s",
                        type(exc).__name__,
                    )
        if settings.DASHBOARD_AGGREGATION_ENABLED:
            aggregate_task = asyncio.create_task(aggregate_loop())
        stress_factory = getattr(app.state, "stress_port_factory", None)
        if settings.DEMO_STRESS_DISPATCHER_IDS:
            port = stress_factory() if stress_factory is not None else ExperimentalStress()
            cache = DemoAcoustics(settings.DEMO_STRESS_DISPATCHER_IDS)
            app.state.demo_acoustics = cache
            stress_task = asyncio.create_task(measurement_loop(port, cache, settings.DEMO_STRESS_INTERVAL_SECONDS))
        yield
    finally:
        if configured_speech:
            app.state.speech_port_factory = None
            app.state.asr_adapter = None
        if stress_task is not None:
            stress_task.cancel()
            await asyncio.gather(stress_task, return_exceptions=True)
            app.state.demo_acoustics = None
        if coordinator is not None:
            if recovery_task is not None:
                recovery_task.cancel()
                await asyncio.gather(recovery_task, return_exceptions=True)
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


@app.get("/health/ai")
async def ai_health():
    """Report adapter configuration, not a successful inference or a clinical guarantee."""
    adapter = getattr(app.state, "asr_adapter", None)
    configured = getattr(app.state, "speech_port_factory", None) is not None
    return {
        "asr": "configured" if configured else "unavailable",
        "asr_device": adapter.device if adapter is not None else None,
        "asr_cpu_fallback": adapter.fallback_active if adapter is not None else False,
        "asr_error": None if configured else getattr(app.state, "asr_error", "model_not_configured"),
        "analysis": "configured" if getattr(app.state, "analysis_coordinator", None) is not None else "unavailable",
        "stress": "configured" if getattr(app.state, "demo_acoustics", None) is not None else "disabled",
        "dashboard": "enabled" if settings.DASHBOARD_AGGREGATION_ENABLED else "disabled",
    }
