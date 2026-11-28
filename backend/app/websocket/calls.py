"""Authenticated demo/live call stream; one active connection per call per process."""
import asyncio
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


@router.websocket("/ws/v1/calls/{call_id}")
async def call_stream(ws: WebSocket, call_id: UUID):
    origin = ws.headers.get("origin")
    if origin not in settings.WS_ALLOWED_ORIGINS:
        await ws.close(code=1008)
        return
    await ws.accept()
    claimed = False
    worker = receive_task = None
    store = buffer = None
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
        buffer = AudioBuffer(call_id)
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
                    worker = asyncio.create_task(SpeechWorker(buffer, store, port, timeout=settings.ASR_TIMEOUT_SECONDS).run())
        elif detail.call.status == "active" and detail.speech_status == "draining":
            await store.transition("failed")
            detail = await store.snapshot()
        await send(ws, WSCallReady(call_id=call_id, next_seq=buffer.next_seq))
        await send(ws, WSCallSnapshot(data=detail))
        last_revision = detail.revision
        loop = asyncio.get_running_loop()
        last_message = loop.time()
        receive_task = asyncio.create_task(receive_frame(ws))
        while True:
            done, _ = await asyncio.wait({receive_task}, timeout=0.5)
            decode_access_token(token)
            detail = await store.snapshot()
            if detail.revision != last_revision:
                last_revision = detail.revision
                await send(ws, WSCallSnapshot(data=detail))
            if worker is not None and worker.done():
                worker.result()
            if not done:
                if loop.time() - last_message > 45:
                    await ws.close(code=1001)
                    return
                continue
            last_message = loop.time()
            try:
                frame = receive_task.result()
                if isinstance(frame, WSPing):
                    await send(ws, WSPong())
                elif isinstance(frame, WSAuth):
                    raise AppError(400, "BAD_REQUEST", "Повторная авторизация не поддерживается")
                elif isinstance(frame, (WSAudio, WSAudioEnd)):
                    if isinstance(frame, WSAudioEnd) and buffer.ended:
                        receive_task = asyncio.create_task(receive_frame(ws))
                        continue
                    if (worker is None or worker.done() or detail.call.status != "active"
                            or detail.call.source not in ("demo_replay", "dual_channel") or detail.speech_status not in ("open", "draining")):
                        raise AppError(409, "AUDIO_ENDED", "Аудиопоток недоступен; используйте ручной режим")
                    if isinstance(frame, WSAudio):
                        await send(ws, buffer.accept(frame.data))
                    else:
                        if not buffer.ended:
                            buffer.end()
                else:
                    raise AppError(400, "BAD_REQUEST", "Неподдерживаемый кадр")
            except AppError as exc:
                await send_error(ws, exc)
                if exc.status_code == 413:
                    await ws.close(code=1009)
                    return
            receive_task = asyncio.create_task(receive_frame(ws))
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
        if receive_task is not None:
            receive_task.cancel()
            await asyncio.gather(receive_task, return_exceptions=True)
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
