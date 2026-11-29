"""Local, bounded window ASR; no network requests or raw-audio files."""
import asyncio
import base64
from dataclasses import dataclass, field
from pathlib import Path
from threading import Lock
from typing import Callable
from uuid import UUID, uuid4

from backend.app.schemas.models import AudioChunk, SpeechBatch, TranscriptSegment

Recognition = tuple[float, float, str]


class LocalWhisperRecognizer:
    def __init__(self, model_path: Path):
        self.model_path = model_path.resolve()
        if not self.model_path.is_dir() or not all((self.model_path / name).is_file() for name in ("model.bin", "tokenizer.json", "config.json")):
            raise ValueError("ASR_MODEL_PATH must point to a complete local model directory")
        self._model = None
        self._lock = Lock()

    def __call__(self, pcm: bytes) -> list[Recognition]:
        # The optional ASR dependency is loaded only when enabled.
        import numpy as np
        from faster_whisper import WhisperModel

        with self._lock:
            if self._model is None:
                self._model = WhisperModel(str(self.model_path), device="cpu", compute_type="int8", local_files_only=True)
            audio = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0
            segments, _ = self._model.transcribe(audio, language="ru", beam_size=1,
                                                     vad_filter=True, condition_on_previous_text=False)
            return [(segment.start, segment.end, segment.text) for segment in segments]


@dataclass
class Channel:
    start_ms: int = 0
    end_ms: int = 0
    raw: bytearray = field(default_factory=bytearray)


class WindowSpeechPort:
    """Finalize short independent windows. Not a word-by-word streaming decoder."""
    def __init__(self, recognize: Callable[[bytes], list[Recognition]], window_ms: int = 3000):
        if not 1000 <= window_ms <= 10000:
            raise ValueError("Invalid ASR window")
        self.recognize = recognize
        self.window_ms = window_ms
        self.call_id: UUID | None = None
        self.channels = {"caller": Channel(), "dispatcher": Channel()}

    async def open(self, call_id: UUID) -> None:
        if self.call_id is not None:
            raise RuntimeError("Speech port already open")
        self.call_id = call_id

    async def _recognize(self, speaker: str, channel: Channel) -> list[TranscriptSegment]:
        if not channel.raw:
            return []
        raw = bytes(channel.raw)
        start = channel.start_ms
        duration = len(raw) // 32
        channel.raw.clear()
        if not any(raw):
            return []
        results = await asyncio.to_thread(self.recognize, raw)
        segments = []
        previous_end = start
        for begin, end, text in results:
            text = text.strip()[:4000]
            start_ms = max(previous_end, start + max(0, round(begin * 1000)))
            end_ms = min(start + duration, start + round(end * 1000))
            if text and end_ms > start_ms:
                segments.append(TranscriptSegment(id=uuid4(), speaker=speaker, text=text,
                                                  start_ms=start_ms, end_ms=end_ms))
                previous_end = end_ms
        return segments

    async def push(self, chunk: AudioChunk):
        if chunk.call_id != self.call_id:
            raise ValueError("Unexpected call ID")
        channel = self.channels[chunk.speaker]
        segments = []
        if channel.raw and chunk.start_ms != channel.end_ms:
            segments.extend(await self._recognize(chunk.speaker, channel))
        if not channel.raw:
            channel.start_ms = chunk.start_ms
        raw = base64.b64decode(chunk.pcm_s16le_b64, validate=True)
        channel.raw.extend(raw)
        channel.end_ms = chunk.start_ms + len(raw) // 32
        if len(channel.raw) >= self.window_ms * 32:
            segments.extend(await self._recognize(chunk.speaker, channel))
        return [SpeechBatch(call_id=chunk.call_id, final_segments=segments)] if segments else []

    async def flush(self, call_id: UUID):
        if call_id != self.call_id:
            raise ValueError("Unexpected call ID")
        segments = []
        for speaker, channel in self.channels.items():
            segments.extend(await self._recognize(speaker, channel))
        return [SpeechBatch(call_id=call_id, final_segments=segments)] if segments else []

    async def close(self, call_id: UUID) -> None:
        if self.call_id == call_id:
            for channel in self.channels.values():
                channel.raw.clear()
            self.channels = {"caller": Channel(), "dispatcher": Channel()}
            self.call_id = None
