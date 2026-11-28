import base64
import wave
from uuid import uuid4

import pytest

from backend.app.core.errors import AppError
from backend.app.services.demo_replay import iter_audio_chunks
from backend.app.websocket.audio_buffer import AudioBuffer
from backend.app.schemas.models import AudioChunk


def wav(path, milliseconds, *, rate=16000, sample=0):
    with wave.open(str(path), "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(rate)
        stream.writeframes(sample.to_bytes(2, "little", signed=True) * (rate * milliseconds // 1000))
    return path


def test_replay_preserves_channels_and_timing(tmp_path):
    caller = wav(tmp_path / "caller.wav", 510, sample=1)
    dispatcher = wav(tmp_path / "dispatcher.wav", 510, sample=-1)
    call_id = uuid4()
    chunks = list(iter_audio_chunks(call_id, caller, dispatcher))
    assert [(c.speaker, c.seq, c.start_ms) for c in chunks] == [
        ("caller", 0, 0), ("dispatcher", 0, 0), ("caller", 1, 250), ("dispatcher", 1, 250)]
    assert all(c.call_id == call_id for c in chunks)
    assert len(base64.b64decode(chunks[-1].pcm_s16le_b64)) == 260 * 32
    assert base64.b64decode(chunks[0].pcm_s16le_b64)[:2] == b"\x01\x00"
    assert base64.b64decode(chunks[1].pcm_s16le_b64)[:2] == b"\xff\xff"


def test_replay_rejects_unsynchronized_or_invalid_tracks(tmp_path):
    caller = wav(tmp_path / "caller.wav", 100)
    dispatcher = wav(tmp_path / "dispatcher.wav", 200)
    with pytest.raises(ValueError, match="equal duration"):
        list(iter_audio_chunks(uuid4(), caller, dispatcher))
    dispatcher = wav(tmp_path / "dispatcher.wav", 100, rate=8000)
    with pytest.raises(ValueError, match="16000"):
        list(iter_audio_chunks(uuid4(), caller, dispatcher))


def chunk(call_id, seq=0, speaker="caller", start=0, sample=0):
    return AudioChunk(call_id=call_id, speaker=speaker, seq=seq, start_ms=start,
                      pcm_s16le_b64=base64.b64encode(bytes([sample, 0]) * 320).decode())


def test_buffer_ack_retry_and_backpressure():
    call_id = uuid4()
    buffer = AudioBuffer(call_id, capacity=1)
    first = chunk(call_id)
    assert buffer.accept(first).next_seq == 1
    assert buffer.accept(first).next_seq == 1
    assert buffer.queue.qsize() == 1
    with pytest.raises(AppError) as exc:
        buffer.accept(chunk(call_id, sample=1))
    assert exc.value.code == "AUDIO_SEQ_CONFLICT"
    second = chunk(call_id, seq=1, start=20)
    with pytest.raises(AppError) as exc:
        buffer.accept(second)
    assert exc.value.code == "AUDIO_BACKPRESSURE"
    assert buffer.next_seq.caller == 1
    buffer.queue.get_nowait()
    buffer.queue.task_done()
    assert buffer.accept(second).next_seq == 2


def test_buffer_channels_and_end():
    call_id = uuid4()
    buffer = AudioBuffer(call_id)
    with pytest.raises(AppError) as exc:
        buffer.accept(chunk(call_id, seq=2))
    assert exc.value.code == "AUDIO_SEQ_GAP"
    with pytest.raises(AppError) as exc:
        buffer.accept(chunk(uuid4()))
    assert exc.value.status_code == 404
    buffer.accept(chunk(call_id))
    with pytest.raises(AppError) as exc:
        buffer.accept(chunk(call_id, seq=1, start=10))
    assert exc.value.code == "VALIDATION_ERROR"
    buffer.accept(chunk(call_id, speaker="dispatcher"))
    assert buffer.next_seq.model_dump() == {"caller": 1, "dispatcher": 1}
    buffer.end()
    buffer.end()
    assert buffer.ended
    with pytest.raises(AppError) as exc:
        buffer.accept(chunk(call_id, seq=1, start=20))
    assert exc.value.code == "AUDIO_ENDED"
