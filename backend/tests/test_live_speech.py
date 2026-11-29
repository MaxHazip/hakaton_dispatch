import asyncio
import base64
from datetime import UTC, datetime
from threading import Event
from uuid import uuid4

import pytest

from backend.app.ai.local_speech import WindowSpeechPort
from backend.app.schemas.models import AudioChunk, TranscriptSegment
from backend.app.services.demo_extraction import extract_explicit_age


def chunk(call_id, seq, start, speaker="caller"):
    return AudioChunk(call_id=call_id, speaker=speaker, seq=seq, start_ms=start,
                      pcm_s16le_b64=base64.b64encode(b"\x01\x00" * 8000).decode())


def test_local_asr_window_and_timestamp_without_model():
    async def scenario():
        call_id = uuid4()
        port = WindowSpeechPort(lambda _pcm: [(0.1, 0.4, "Учебная реплика")], window_ms=1000)
        await port.open(call_id)
        assert await port.push(chunk(call_id, 0, 1000)) == []
        batch = (await port.push(chunk(call_id, 1, 1500)))[0]
        assert batch.final_segments[0].start_ms == 1100
        assert batch.final_segments[0].end_ms == 1400
        assert batch.final_segments[0].speaker == "caller"
        assert await port.push(chunk(call_id, 0, 0, "dispatcher")) == []
        tail = (await port.flush(call_id))[0].final_segments[0]
        assert tail.speaker == "dispatcher" and tail.start_ms == 100
        await port.close(call_id)
        assert not port.channels["dispatcher"].raw
    asyncio.run(scenario())


def test_extracts_only_explicit_self_report_and_preserves_unknown():
    def segment(text, speaker="caller"):
        return TranscriptSegment(id=uuid4(), speaker=speaker, text=text, start_ms=0, end_ms=100)
    first = segment("Здравствуйте, мне 30 лет.")
    fact = extract_explicit_age([first, segment("Мне 20 лет", "dispatcher")])
    assert fact.value == 30 and fact.evidence_segment_ids == [first.id]
    assert extract_explicit_age([segment("Учебный разговор")]).status == "unknown"
    assert extract_explicit_age([first, segment("Мне 31 год")]).status == "conflict"


@pytest.mark.parametrize("with_preview,slow_snapshot", [(False, False), (True, False), (False, True)])
def test_live_ws_accepts_dual_channel(monkeypatch, with_preview, slow_snapshot):
    from fastapi.testclient import TestClient
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://test:test@127.0.0.1:5432/test")
    monkeypatch.setenv("SECRET_KEY", "unit-test-only-not-for-production-1234")
    from backend.app.main import app
    from backend.app.core.security import create_access_token
    from backend.app.schemas.models import CallDetail, CallSummary, Contact, TriageSuggestion, WSTranscriptPartial
    from backend.app.websocket import calls
    monkeypatch.setattr(calls.settings, "ASR_PREVIEW_ENABLED", with_preview)

    call_id, dispatcher_id = uuid4(), uuid4()
    detail = CallDetail(call=CallSummary(id=call_id, shift_id=uuid4(), dispatcher_id=dispatcher_id,
                       status="active", source="dual_channel", started_at=datetime.now(UTC)),
                       revision=0, transcript_revision=0, analysis_revision=0, analysis_input_revision=0,
                       speech_status="open", contact=Contact(), transcript=[], facts=[], questions=[],
                       suggestion=TriageSuggestion(status="pending", priority=None))

    class Store:
        def __init__(self, *_): pass
        reads = 0
        delayed_snapshot_started = Event()
        release_snapshot = Event()
        delayed_snapshot_finished = False

        async def snapshot(self):
            Store.reads += 1
            if slow_snapshot and Store.reads == 2:
                Store.delayed_snapshot_started.set()
                await asyncio.to_thread(Store.release_snapshot.wait, 1)
                Store.delayed_snapshot_finished = True
            return detail.model_copy(deep=True)
        async def transition(self, status, batches=()):
            if detail.speech_status != status:
                detail.speech_status = status
                detail.revision += 1
            return True

    class PreviewPort(WindowSpeechPort):
        closed = False

        async def push(self, audio):
            self.closed = audio.speaker == "caller" and audio.seq == 1
            return await super().push(audio)

        async def preview(self, call_id, speaker, *, allow_inference):
            if self.closed or allow_inference:
                return WSTranscriptPartial(call_id=call_id, speaker=speaker, start_ms=0,
                                           text="" if self.closed else "Preview")
            return None

    monkeypatch.setattr(calls, "SpeechStore", Store)
    monkeypatch.setattr(app.state, "speech_port_factory", lambda: (PreviewPort if with_preview else WindowSpeechPort)(lambda _: []), raising=False)
    token, _ = create_access_token(dispatcher_id)
    client = TestClient(app)
    with client.websocket_connect(f"/ws/v1/calls/{call_id}", headers={"Origin": "http://localhost:5173"}) as ws:
        ws.send_json({"type": "auth", "access_token": token})
        assert ws.receive_json()["type"] == "auth.ok"
        assert ws.receive_json()["type"] == "call.ready"
        assert ws.receive_json()["type"] == "call.snapshot"
        if slow_snapshot:
            assert Store.delayed_snapshot_started.wait(2)
        ws.send_json({"type": "audio.chunk", "data": chunk(call_id, 0, 0).model_dump(mode="json")})
        assert ws.receive_json()["type"] == "audio.ack"
        if slow_snapshot:
            assert not Store.delayed_snapshot_finished, "Audio ACK waited for an unrelated snapshot"
            Store.release_snapshot.set()
        if with_preview:
            first = ws.receive_json()
            assert (first["type"], first["speaker"]) == ("transcript.partial", "caller")
            assert detail.revision == 0
            ws.send_json({"type": "audio.chunk", "data": chunk(call_id, 0, 0, "dispatcher").model_dump(mode="json")})
            assert ws.receive_json()["type"] == "audio.ack"
            second = ws.receive_json()
            assert (second["type"], second["speaker"]) == ("transcript.partial", "dispatcher")
            ws.send_json({"type": "audio.chunk", "data": chunk(call_id, 1, 500).model_dump(mode="json")})
            assert ws.receive_json()["type"] == "audio.ack"
            clear = ws.receive_json()
            assert (clear["type"], clear["speaker"], clear["start_ms"], clear["text"]) == (
                "transcript.partial", "caller", 0, "",
            )
        ws.send_json({"type": "audio.end"})
        for _ in range(4):
            frame = ws.receive_json()
            if frame["type"] == "call.snapshot" and frame["data"]["speech_status"] == "complete":
                break
        else:
            raise AssertionError("Expected completed audio stream")
