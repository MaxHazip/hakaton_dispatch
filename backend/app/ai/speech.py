"""Local Russian speech recognition for separate caller and dispatcher channels."""

import asyncio
import base64
import sys
from array import array
from dataclasses import dataclass, field, replace
from hashlib import sha256
from threading import Lock
from uuid import UUID, uuid5

from backend.app.ai.acoustics import BYTES_PER_MS, VOICE_RMS, DispatcherAcoustics
from backend.app.ai.ports import AIUnavailable
from backend.app.schemas.models import AudioChunk, Speaker, SpeechBatch, TranscriptSegment

_FRAME_MS = 20
_END_SILENCE_MS = 700
_LEADING_AUDIO_BYTES = 160 * BYTES_PER_MS
_TRAILING_AUDIO_MS = 160
_MAX_WINDOW_MS = 15_000


def _is_voiced(pcm: bytes) -> bool:
    samples = array("h", pcm)
    if sys.byteorder == "big":
        samples.byteswap()
    return sum(sample * sample for sample in samples) >= len(samples) * VOICE_RMS**2


@dataclass(frozen=True)
class _Window:
    start_ms: int
    pcm: bytes

    @property
    def end_ms(self) -> int:
        return self.start_ms + len(self.pcm) // BYTES_PER_MS


@dataclass
class _Channel:
    end_ms: int = 0
    start_ms: int = 0
    last_voice_ms: int = 0
    pcm: bytearray = field(default_factory=bytearray)
    preceding_silence: bytes = b""
    accepted: list[tuple[int, bytes]] = field(default_factory=list)
    acoustics: DispatcherAcoustics | None = None

    def append(self, pcm: bytes, start_ms: int) -> list[_Window]:
        windows = []
        if start_ms > self.end_ms:
            if self.pcm:
                windows.append(self.finish())
            self.preceding_silence = b""

        offset = 0
        while offset < len(pcm):
            frame_start = start_ms + offset // BYTES_PER_MS
            frame_ms = _FRAME_MS
            if self.pcm:
                frame_ms = min(frame_ms, self.start_ms + _MAX_WINDOW_MS - frame_start)
            frame = pcm[offset : offset + frame_ms * BYTES_PER_MS]
            offset += len(frame)
            frame_end = frame_start + len(frame) // BYTES_PER_MS
            if _is_voiced(frame):
                if not self.pcm:
                    self.start_ms = frame_start - len(self.preceding_silence) // BYTES_PER_MS
                    self.pcm.extend(self.preceding_silence)
                    self.preceding_silence = b""
                self.last_voice_ms = frame_end
            elif not self.pcm:
                self.preceding_silence = (self.preceding_silence + frame)[-_LEADING_AUDIO_BYTES:]
                continue

            self.pcm.extend(frame)
            silence_ms = frame_end - self.last_voice_ms
            window_ms = frame_end - self.start_ms
            if silence_ms >= _END_SILENCE_MS or window_ms >= _MAX_WINDOW_MS:
                windows.append(self.finish())

        self.end_ms = start_ms + len(pcm) // BYTES_PER_MS
        return windows

    def finish(self) -> _Window:
        retained_bytes = (self.last_voice_ms - self.start_ms + _TRAILING_AUDIO_MS) * BYTES_PER_MS
        window = _Window(self.start_ms, bytes(self.pcm[:retained_bytes]))
        self.pcm.clear()
        return window


class FasterWhisperSpeech:
    """Share a loaded model across calls served by this adapter instance."""

    def __init__(self, model: str, *, device: str, compute_type: str, beam_size: int = 5, hotwords: str | None = None):
        self._model_name_or_path = model
        self._device = device
        self._compute_type = compute_type
        self._beam_size = beam_size
        self._hotwords = hotwords
        self._model = None
        self._model_lock = Lock()
        self._operations = asyncio.Lock()
        self._calls: dict[UUID, dict[Speaker, _Channel]] = {}

    async def warmup(self) -> None:
        """Load the model once, outside the event loop."""
        await asyncio.to_thread(self._load_model)

    def _load_model(self) -> None:
        with self._model_lock:
            if self._model is None:
                try:
                    from faster_whisper import WhisperModel

                    self._model = WhisperModel(
                        self._model_name_or_path, device=self._device, compute_type=self._compute_type
                    )
                except Exception as exc:
                    raise AIUnavailable("Unable to load the Faster Whisper model") from exc

    async def open(self, call_id: UUID) -> None:
        async with self._operations:
            if call_id in self._calls:
                raise ValueError("Speech call is already open")
            await self.warmup()
            self._calls[call_id] = {"caller": _Channel(), "dispatcher": _Channel(acoustics=DispatcherAcoustics())}

    async def push(self, chunk: AudioChunk) -> list[SpeechBatch]:
        async with self._operations:
            channels = self._require_call(chunk.call_id)
            active = channels[chunk.speaker]
            next_seq = len(active.accepted)
            if chunk.seq > next_seq:
                raise ValueError("AUDIO_SEQ_GAP")
            pcm = base64.b64decode(chunk.pcm_s16le_b64, validate=True)
            signature = (chunk.start_ms, sha256(pcm).digest())
            if chunk.seq < next_seq:
                if active.accepted[chunk.seq] != signature:
                    raise ValueError("AUDIO_SEQ_CONFLICT")
                return []
            if chunk.start_ms < active.end_ms:
                raise ValueError("Speech channel chunks must not overlap")

            # Commit the window and sequence only after all inference for this chunk succeeds.
            candidate = replace(active, pcm=active.pcm.copy())
            windows = candidate.append(pcm, chunk.start_ms)
            batches = await self._batches(chunk.call_id, [(chunk.speaker, window) for window in windows])
            if candidate.acoustics is not None:
                segments = batches[0].final_segments if batches else []
                candidate.acoustics, update = await candidate.acoustics.advance(pcm, chunk.start_ms, segments)
                if update is not None:
                    if batches:
                        batches[0].dispatcher_acoustics = update
                    else:
                        batches = [SpeechBatch(call_id=chunk.call_id, dispatcher_acoustics=update)]
            candidate.accepted.append(signature)
            channels[chunk.speaker] = candidate
            return batches

    async def flush(self, call_id: UUID) -> list[SpeechBatch]:
        async with self._operations:
            channels = self._require_call(call_id)
            pending = {
                speaker: replace(channel, pcm=channel.pcm.copy(), preceding_silence=b"")
                for speaker, channel in channels.items()
            }
            windows = [(speaker, channel.finish()) for speaker, channel in pending.items() if channel.pcm]
            batches = await self._batches(call_id, windows)
            self._calls[call_id] = pending
            return batches

    async def close(self, call_id: UUID) -> None:
        async with self._operations:
            self._calls.pop(call_id, None)

    def _require_call(self, call_id: UUID) -> dict[Speaker, _Channel]:
        try:
            return self._calls[call_id]
        except KeyError:
            raise ValueError("Speech call is not open") from None

    async def _batches(self, call_id: UUID, windows: list[tuple[Speaker, _Window]]) -> list[SpeechBatch]:
        segments = []
        for speaker, window in windows:
            segments.extend(await asyncio.to_thread(self._transcribe, call_id, speaker, window))
        segments.sort(key=lambda segment: (segment.start_ms, segment.id))
        return [SpeechBatch(call_id=call_id, final_segments=segments)] if segments else []

    def _transcribe(self, call_id: UUID, speaker: Speaker, window: _Window) -> list[TranscriptSegment]:
        with self._model_lock:
            try:
                import numpy as np

                audio = np.frombuffer(window.pcm, dtype="<i2").astype(np.float32) / 32768
                options = {"hotwords": self._hotwords} if self._hotwords else {}
                recognized, _ = self._model.transcribe(
                    audio, language="ru", condition_on_previous_text=False, beam_size=self._beam_size, **options
                )
                segments = []
                next_start = window.start_ms
                window_end = window.end_ms
                for result in recognized:
                    start_ms = max(next_start, window.start_ms + round(result.start * 1000))
                    end_ms = min(window_end, window.start_ms + round(result.end * 1000))
                    text = result.text.strip()
                    if text and start_ms < end_ms:
                        segments.append(
                            TranscriptSegment(
                                id=uuid5(call_id, f"{speaker}:{start_ms}:{end_ms}"),
                                speaker=speaker,
                                text=text,
                                start_ms=start_ms,
                                end_ms=end_ms,
                            )
                        )
                        next_start = end_ms
                return segments
            except Exception as exc:
                raise AIUnavailable("Faster Whisper transcription failed") from exc
