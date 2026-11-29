import asyncio
import json
import re
from dataclasses import dataclass, field
from typing import Literal

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from backend.app.core.config import settings

router = APIRouter()

Role = Literal["caller", "dispatcher"]

ROOM_PATTERN = re.compile(r"^[A-Za-z0-9_-]{32,64}$")


@dataclass
class Participant:
    socket: WebSocket
    send_lock: asyncio.Lock = field(
        default_factory=asyncio.Lock
    )

    async def send(self, message: dict):
        async with self.send_lock:
            await self.socket.send_json(message)


class SignalingManager:
    def __init__(self):
        self.rooms: dict[str, dict[str, Participant]] = {}
        self.lock = asyncio.Lock()

    async def connect(
        self,
        room_id: str,
        role: str,
        participant: Participant,
    ) -> bool:
        async with self.lock:
            room = self.rooms.setdefault(room_id, {})

            if role in room:
                return False

            room[role] = participant
            return True

    async def get_peer(
        self,
        room_id: str,
        role: str,
    ) -> Participant | None:
        opposite_role = (
            "dispatcher"
            if role == "caller"
            else "caller"
        )

        async with self.lock:
            return self.rooms.get(
                room_id, {}
            ).get(opposite_role)

    async def send_to_peer(
        self,
        room_id: str,
        role: str,
        message: dict,
    ) -> bool:
        peer = await self.get_peer(room_id, role)

        if peer is None:
            return False

        try:
            await peer.send(message)
            return True
        except (RuntimeError, WebSocketDisconnect, OSError):
            return False

    async def disconnect(
        self,
        room_id: str,
        role: str,
        participant: Participant,
    ):
        async with self.lock:
            room = self.rooms.get(room_id)

            if room is None:
                return

            if room.get(role) is participant:
                room.pop(role)

            if not room:
                self.rooms.pop(room_id, None)


manager = SignalingManager()


@router.websocket(
    "/ws/v1/signaling/{room_id}/{role}"
)
async def signaling(
    websocket: WebSocket,
    room_id: str,
    role: str,
):
    origin = websocket.headers.get("origin")

    if origin not in settings.WS_ALLOWED_ORIGINS:
        await websocket.close(code=1008)
        return

    if (
        role not in ("caller", "dispatcher")
        or not ROOM_PATTERN.fullmatch(room_id)
    ):
        await websocket.close(code=1008)
        return

    await websocket.accept()

    participant = Participant(websocket)

    connected = await manager.connect(
        room_id,
        role,
        participant,
    )

    if not connected:
        await participant.send({
            "type": "error",
            "message": "Эта роль уже занята",
        })
        await websocket.close(code=1008)
        return

    allowed_events = {
        "call.request",
        "call.accept",
        "call.reject",
        "call.hangup",
        "webrtc.offer",
        "webrtc.answer",
        "webrtc.ice",
    }

    try:
        peer = await manager.get_peer(room_id, role)

        await participant.send({
            "type": "connected",
            "room_id": room_id,
            "role": role,
            "peer_online": peer is not None,
        })

        await manager.send_to_peer(
            room_id,
            role,
            {
                "type": "peer.connected",
                "role": role,
            },
        )

        while True:
            raw = await asyncio.wait_for(
                websocket.receive_text(),
                timeout=90,
            )

            if len(raw.encode("utf-8")) > 65536:
                await websocket.close(code=1009)
                return

            try:
                data = json.loads(raw)
            except json.JSONDecodeError:
                await participant.send({
                    "type": "error",
                    "message": "Некорректный JSON",
                })
                continue

            if not isinstance(data, dict):
                continue

            event_type = data.get("type")

            if event_type == "ping":
                await participant.send({
                    "type": "pong",
                })
                continue

            if (
                not isinstance(event_type, str)
                or event_type not in allowed_events
            ):
                await participant.send({
                    "type": "error",
                    "message": "Неизвестное событие",
                })
                continue

            if event_type == "call.request" and role != "caller":
                continue

            if (
                event_type in {"call.accept", "call.reject"}
                and role != "dispatcher"
            ):
                continue

            message = {
                "type": event_type,
                "from": role,
                "data": data.get("data"),
            }

            delivered = await manager.send_to_peer(
                room_id,
                role,
                message,
            )

            if not delivered:
                await participant.send({
                    "type": "peer.unavailable",
                })

    except WebSocketDisconnect:
        pass

    except TimeoutError:
        await websocket.close(code=1001)

    finally:
        await manager.disconnect(
            room_id,
            role,
            participant,
        )

        await manager.send_to_peer(
            room_id,
            role,
            {
                "type": "peer.disconnected",
                "role": role,
            },
        )