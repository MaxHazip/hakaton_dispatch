"""Read-only, role-scoped personal and department snapshot streams."""
import asyncio

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import TypeAdapter, ValidationError

from backend.app.core.config import settings
from backend.app.core.database import async_session_maker
from backend.app.core.errors import AppError
from backend.app.core.security import decode_access_token
from backend.app.repositories.dispatch import DispatchRepository
from backend.app.repositories.shifts import ShiftRepository
from backend.app.repositories.stress import StressRepository
from backend.app.schemas.models import ReadClientFrame, WSAuth, WSAuthed, WSDashboard, WSPing, WSPong, WSStress
from backend.app.services.dashboard import DashboardService
from backend.app.services.stress import StressService
from backend.app.websocket.calls import send, send_error

router = APIRouter()
frames = TypeAdapter(ReadClientFrame)


async def receive(ws: WebSocket):
    msg = await ws.receive()
    if msg["type"] == "websocket.disconnect":
        raise WebSocketDisconnect(msg.get("code", 1000))
    raw = msg.get("text")
    if raw is None or len(raw.encode("utf-8")) > 65536:
        raise AppError(400, "BAD_REQUEST", "Некорректный кадр")
    try:
        return frames.validate_json(raw)
    except ValidationError as exc:
        raise AppError(422, "VALIDATION_ERROR", "Некорректный кадр") from exc


async def snapshot(token: str, personal: bool):
    user_id = decode_access_token(token)
    async with async_session_maker() as session:
        if personal:
            data = await StressService(DispatchRepository(session), ShiftRepository(session), StressRepository(session)).current(user_id)
            return WSStress(data=data)
        return WSDashboard(data=await DashboardService(session).dashboard(user_id))


async def stream(ws: WebSocket, personal: bool):
    if ws.headers.get("origin") not in settings.WS_ALLOWED_ORIGINS:
        await ws.close(code=1008)
        return
    await ws.accept()
    task = None
    try:
        first = await asyncio.wait_for(receive(ws), 5)
        if not isinstance(first, WSAuth):
            raise AppError(401, "AUTH_REQUIRED", "Требуется авторизация")
        token = first.access_token
        frame = await snapshot(token, personal)
        await send(ws, WSAuthed())
        await send(ws, frame)
        revision = frame.data.revision
        loop = asyncio.get_running_loop()
        last = loop.time()
        task = asyncio.create_task(receive(ws))
        while True:
            done, _ = await asyncio.wait({task}, timeout=2)
            frame = await snapshot(token, personal)
            if frame.data.revision != revision:
                revision = frame.data.revision
                await send(ws, frame)
            if done:
                message = task.result()
                if not isinstance(message, WSPing):
                    raise AppError(400, "BAD_REQUEST", "Ожидался ping")
                await send(ws, WSPong())
                last = loop.time()
                task = asyncio.create_task(receive(ws))
            elif loop.time() - last > 45:
                await ws.close(code=1001)
                return
    except WebSocketDisconnect:
        pass
    except (AppError, TimeoutError) as exc:
        error = exc if isinstance(exc, AppError) else AppError(401, "AUTH_REQUIRED", "Требуется авторизация")
        await send_error(ws, error)
        await ws.close(code=1008)
    except Exception:
        try:
            await send_error(ws, AppError(503, "SERVICE_UNAVAILABLE", "Поток временно недоступен"))
            await ws.close(code=1011)
        except (RuntimeError, WebSocketDisconnect, OSError):
            pass
    finally:
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


@router.websocket("/ws/v1/me")
async def me(ws: WebSocket):
    await stream(ws, True)


@router.websocket("/ws/v1/dashboard")
async def dashboard(ws: WebSocket):
    await stream(ws, False)
