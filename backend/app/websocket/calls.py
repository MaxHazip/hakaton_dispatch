"""Authenticated demo/live call stream; one active connection per call per process."""
import asyncio
import logging
from uuid import UUID

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import TypeAdapter, ValidationError

from backend.app.core.config import settings
from backend.app.core.errors import AppError
from backend.app.core.security import decode_access_token
from backend.app.schemas.models import (CallClientFrame, ErrorBody, WSAuth, WSAuthed,
                                        WSAudio, WSAudioEnd, WSCallReady, WSCallSnapshot, WSError,
                                        WSPing, WSPong)
from backend.app.services.speech import SpeechStore
from backend.app.websocket.audio_buffer import AudioBuffer
from backend.app.websocket.speech_worker import SpeechWorker

router = APIRouter()
frames = TypeAdapter(CallClientFrame)
active_calls: set[UUID] = set()
logger = logging.getLogger(__name__)
SNAPSHOT_INTERVAL = 0.25
METRICS_INTERVAL = 10


async def receive_frame(ws: WebSocket):
    message = await ws.receive()
    if message["type"] == "websocket.disconnect":
        raise WebSocketDisconnect(message.get("code", 1000))
    raw = message.get("text")
    if raw is None:
        raise AppError(400, "BAD_REQUEST", "Требуется JSON text frame")
    if len(raw.encode("utf-8")) > 65536:
        raise AppError(413, "BAD_REQUEST", "Слишком большой кадр")
    try:
        return frames.validate_json(raw)
    except ValidationError as exc:
        raise AppError(422, "VALIDATION_ERROR", "Некорректный кадр") from exc


async def send(ws, frame):
    await ws.send_text(frame.model_dump_json())


async def send_error(ws, exc: AppError):
    await send(ws, WSError(error=ErrorBody(code=exc.code, message=exc.message, retryable=exc.retryable)))


def log_metrics(call_id, buffer, worker, elapsed, snapshot_ms, send_ms):
    logger.info(
        "Audio intake call=%s chunks=%d queue=%d/%d peak=%d backpressure=%d pcm_ms_per_second=%.0f "
        "snapshot_max_ms=%.1f snapshot_send_max_ms=%.1f worker=%s",
        call_id, buffer.accepted, buffer.queue.qsize(), buffer.queue.maxsize, buffer.peak_depth,
        buffer.backpressure, buffer.audio_ms / max(elapsed, 0.001), snapshot_ms, send_ms,
        worker.metrics if worker is not None else {},
    )


@router.websocket("/ws/v1/calls/{call_id}")
async def call_stream(ws: WebSocket, call_id: UUID):
    origin = ws.headers.get("origin")
    if origin not in settings.WS_ALLOWED_ORIGINS:
        await ws.close(code=1008)
        return
    await ws.accept()
    claimed = False
    worker = receiver = publisher = None
    store = buffer = None
    speech_worker = None
    last_partials = {}
    intake_started = None
    snapshot_ms = snapshot_send_ms = 0.0
    try:
        try:
            first = await asyncio.wait_for(receive_frame(ws), timeout=5)
        except TimeoutError:
            raise AppError(401, "AUTH_REQUIRED", "Требуется авторизация")
        if not isinstance(first, WSAuth):
            raise AppError(401, "AUTH_REQUIRED", "Требуется авторизация")
        token = first.access_token
        dispatcher_id = decode_access_token(token)
        coordinator = getattr(ws.app.state, "analysis_coordinator", None)
        acoustics = getattr(ws.app.state, "demo_acoustics", None)
        if acoustics is not None:
            store = SpeechStore(dispatcher_id, call_id, coordinator, acoustics)
        elif coordinator is not None:
            store = SpeechStore(dispatcher_id, call_id, coordinator)
        else:
            store = SpeechStore(dispatcher_id, call_id)
        detail = await store.snapshot()
        if call_id in active_calls:
            raise AppError(409, "CALL_ACTIVE", "Вызов уже открыт в другом соединении")
        active_calls.add(call_id)
        claimed = True
        await send(ws, WSAuthed())
        buffer = AudioBuffer(call_id, capacity=settings.ASR_QUEUE_CAPACITY)
        # No automatic restart with partial transcription: preserve committed text.
        if detail.call.status == "active" and detail.call.source in ("demo_replay", "dual_channel") and detail.speech_status == "open":
            factory = getattr(ws.app.state, "speech_port_factory", None)
            if factory is None or detail.transcript_revision:
                await store.transition("failed")
                detail = await store.snapshot()
            else:
                try:
                    port = factory()
                except Exception:
                    await store.transition("failed")
                    detail = await store.snapshot()
                else:
                    speech_worker = SpeechWorker(
                        buffer,
                        store,
                        port,
                        timeout=settings.ASR_TIMEOUT_SECONDS,
                        preview_enabled=settings.ASR_PREVIEW_ENABLED if settings.ASR_PREVIEW_ENABLED is not None else getattr(port, "device", settings.ASR_DEVICE) == "cuda",
                    )

                    worker = asyncio.create_task(
                        speech_worker.run()
                    )
        elif detail.call.status == "active" and detail.speech_status == "draining":
            await store.transition("failed")
            detail = await store.snapshot()
        await send(ws, WSCallReady(call_id=call_id, next_seq=buffer.next_seq))
        await send(ws, WSCallSnapshot(data=detail))
        last_revision = detail.revision
        loop = asyncio.get_running_loop()
        intake_started = loop.time()
        send_lock = asyncio.Lock()

        async def send_ordered(frame):
            async with send_lock:
                await send(ws, frame)

        async def close_ordered(code):
            async with send_lock:
                await ws.close(code=code)

        async def receive_audio():
            while True:
                try:
                    async with asyncio.timeout(45):
                        frame = await receive_frame(ws)
                    decode_access_token(token)
                    if isinstance(frame, WSPing):
                        await send_ordered(WSPong())
                    elif isinstance(frame, WSAuth):
                        raise AppError(400, "BAD_REQUEST", "Соединение уже авторизовано")
                    elif isinstance(frame, (WSAudio, WSAudioEnd)):
                        if isinstance(frame, WSAudioEnd) and buffer.ended:
                            continue
                        if (worker is None or worker.done() or detail.call.status != "active"
                                or detail.call.source not in ("demo_replay", "dual_channel")
                                or detail.speech_status not in ("open", "draining")):
                            raise AppError(409, "AUDIO_ENDED", "Приём аудио для этого вызова завершён")
                        if isinstance(frame, WSAudio):
                            await send_ordered(buffer.accept(frame.data))
                        else:
                            buffer.end()
                except TimeoutError:
                    await close_ordered(1001)
                    return
                except AppError as exc:
                    await send_ordered(WSError(error=ErrorBody(code=exc.code, message=exc.message, retryable=exc.retryable)))
                    if exc.status_code in (401, 413):
                        await close_ordered(1008 if exc.status_code == 401 else 1009)
                        return

        async def publish_updates():
            nonlocal detail, last_revision, snapshot_ms, snapshot_send_ms
            next_metrics = loop.time() + METRICS_INTERVAL
            while True:
                if speech_worker is not None:
                    try:
                        async with asyncio.timeout(SNAPSHOT_INTERVAL):
                            await speech_worker.partial_changed.wait()
                    except TimeoutError:
                        pass
                    speech_worker.partial_changed.clear()
                    partials = tuple(speech_worker.partials.values())
                else:
                    await asyncio.sleep(SNAPSHOT_INTERVAL)
                    partials = ()
                decode_access_token(token)
                started = loop.time()
                detail = await store.snapshot()
                snapshot_ms = max(snapshot_ms, (loop.time() - started) * 1000)
                if detail.revision != last_revision:
                    last_revision = detail.revision
                    started = loop.time()
                    await send_ordered(WSCallSnapshot(data=detail))
                    snapshot_send_ms = max(snapshot_send_ms, (loop.time() - started) * 1000)
                if detail.call.status != "active":
                    return
                if speech_worker is not None and detail.speech_status == "open" and not buffer.ended:
                    for partial in partials:
                        if (speech_worker.partials.get(partial.speaker) is partial
                                and last_partials.get(partial.speaker) != partial
                                and not any(
                                    partial.text and partial.start_ms is not None
                                    and segment.speaker == partial.speaker and segment.end_ms > partial.start_ms
                                    for segment in detail.transcript
                                )):
                            await send_ordered(partial)
                            last_partials[partial.speaker] = partial
                if worker is not None and worker.done():
                    worker.result()
                if loop.time() >= next_metrics:
                    log_metrics(call_id, buffer, speech_worker, loop.time() - intake_started, snapshot_ms, snapshot_send_ms)
                    next_metrics = loop.time() + METRICS_INTERVAL

        # Intake has no database or ASR await between decoding an audio frame and sending its ACK.
        receiver = asyncio.create_task(receive_audio())
        publisher = asyncio.create_task(publish_updates())
        done, pending = await asyncio.wait({receiver, publisher}, return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        for task in done:
            task.result()
    except WebSocketDisconnect:
        pass
    except AppError as exc:
        await send_error(ws, exc)
        await ws.close(code=1008)
    except Exception:
        try:
            await send_error(ws, AppError(503, "SERVICE_UNAVAILABLE", "Поток временно недоступен"))
            await ws.close(code=1011)
        except (RuntimeError, WebSocketDisconnect, OSError):
            pass
    finally:
        pending = [task for task in (receiver, publisher) if task is not None]
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        if intake_started is not None:
            log_metrics(call_id, buffer, speech_worker, loop.time() - intake_started, snapshot_ms, snapshot_send_ms)
        if worker is not None:
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)
            # Disconnection before completion means audio may have been lost.
            # Preserve committed text and enable explicit manual completion.
            try:
                await store.transition("failed")
            except Exception:
                pass
        if claimed:
            active_calls.discard(call_id)
