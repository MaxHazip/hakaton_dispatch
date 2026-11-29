"""Bounded per-call audio intake for the demo replay transport.

All methods must run on the same event loop. ACK means queued, not persisted.
No raw audio is written to disk by this module.
"""
from asyncio import Queue, QueueFull
import base64
import hashlib
from time import monotonic
from uuid import UUID

from backend.app.core.errors import AppError
from backend.app.schemas.models import AudioChunk, NextSeq, WSAck


class AudioBuffer:
    def __init__(self, call_id: UUID, capacity: int = 32, max_chunks_per_channel: int = 36000):
        if capacity < 1 or max_chunks_per_channel < 1:
            raise ValueError("Buffer limits must be positive")
        self.call_id = call_id
        self.queue: Queue[AudioChunk] = Queue(maxsize=capacity)
        self.max_chunks = max_chunks_per_channel
        self._next = {"caller": 0, "dispatcher": 0}
        self._end_ms = {"caller": 0, "dispatcher": 0}
        self._digests: dict[tuple[str, int], bytes] = {}
        self._ended = False
        self.accepted = self.audio_ms = self.peak_depth = self.backpressure = 0
        self.enqueued_at: dict[tuple[str, int], float] = {}

    @property
    def next_seq(self) -> NextSeq:
        return NextSeq(**self._next)

    @property
    def ended(self) -> bool:
        return self._ended

    def accept(self, chunk: AudioChunk) -> WSAck:
        if chunk.call_id != self.call_id:
            raise AppError(404, "NOT_FOUND", "Вызов не найден")
        speaker, seq = chunk.speaker, chunk.seq
        expected = self._next[speaker]
        raw = base64.b64decode(chunk.pcm_s16le_b64, validate=True)
        digest = hashlib.sha256(str(chunk.start_ms).encode() + b":" + raw).digest()
        if seq < expected:
            if self._digests.get((speaker, seq)) != digest:
                raise AppError(409, "AUDIO_SEQ_CONFLICT", "Содержимое чанка изменилось")
            return WSAck(speaker=speaker, seq=seq, next_seq=expected)
        if self._ended:
            raise AppError(409, "AUDIO_ENDED", "Аудиопоток завершён")
        if seq != expected:
            raise AppError(409, "AUDIO_SEQ_GAP", "Нарушена последовательность чанков", retryable=True)
        if expected >= self.max_chunks or chunk.start_ms + len(raw) // 32 > 720000:
            raise AppError(400, "AUDIO_LIMIT", "Превышен лимит учебной записи")
        if chunk.start_ms < self._end_ms[speaker]:
            raise AppError(422, "VALIDATION_ERROR", "Аудиочанки перекрываются")
        try:
            self.queue.put_nowait(chunk)
        except QueueFull as exc:
            self.backpressure += 1
            raise AppError(429, "AUDIO_BACKPRESSURE", "Очередь заполнена", retryable=True) from exc
        self.enqueued_at[(speaker, seq)] = monotonic()
        self.accepted += 1
        self.audio_ms += len(raw) // 32
        self.peak_depth = max(self.peak_depth, self.queue.qsize())
        self._digests[(speaker, seq)] = digest
        self._next[speaker] += 1
        self._end_ms[speaker] = chunk.start_ms + len(raw) // 32
        return WSAck(speaker=speaker, seq=seq, next_seq=self._next[speaker])

    def end(self) -> None:
        """Stop new intake; consumer drains queue before calling SpeechPort.flush."""
        self._ended = True
