import asyncio
from uuid import uuid4

import pytest

from backend.app.ai.gigaam_speech import GigaAMSpeech
from backend.app.ai.ports import AIUnavailable
from backend.app.ai.speech import _Window
from backend.app.ai.tests.test_speech import chunk


def test_gigaam_preserves_channel_and_replay_without_loading_whisper(monkeypatch):
    speech = GigaAMSpeech()
    requests = []

    def request(method, path, pcm=None):
        if path == "/health":
            return {"status": "ok", "model": "v4_rnnt"}
        requests.append(pcm)
        return {"text": "Мне 30 лет."}

    monkeypatch.setattr(speech, "_request", request)

    async def run():
        call_id = uuid4()
        await speech.open(call_id)
        try:
            for speaker in ("caller", "dispatcher"):
                item = chunk(call_id, speaker, 0, 0, 1000, voiced=True)
                assert await speech.push(item) == []
                assert await speech.push(item) == []
            batches = await speech.flush(call_id)
            assert len(batches) == 1
            segments = batches[0].final_segments
            assert {segment.speaker for segment in segments} == {"caller", "dispatcher"}
            assert len({segment.id for segment in segments}) == 2
            assert all(segment.text == "Мне 30 лет." for segment in segments)
            assert len(requests) == 2 and requests[0] != requests[1]
            assert await speech.flush(call_id) == []
        finally:
            await speech.close(call_id)

    asyncio.run(run())


def test_empty_or_invalid_worker_output(monkeypatch):
    speech = GigaAMSpeech()
    window = _Window(0, bytes(32000))
    monkeypatch.setattr(speech, "_request", lambda *args: {"text": ""})
    assert speech._transcribe(uuid4(), "caller", window) == []
    monkeypatch.setattr(speech, "_request", lambda *args: {"text": 30})
    with pytest.raises(AIUnavailable):
        speech._transcribe(uuid4(), "caller", window)
