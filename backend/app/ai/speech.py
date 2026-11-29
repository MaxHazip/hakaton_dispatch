"""Local Russian speech recognition for separate caller and dispatcher channels."""

import asyncio
import base64
import re
import sys
from array import array
from dataclasses import dataclass, field, replace
from hashlib import sha256
from threading import Lock
from uuid import UUID, uuid5
import logging
import time
from backend.app.ai.acoustics import BYTES_PER_MS, VOICE_RMS, DispatcherAcoustics
from backend.app.ai.ports import AIUnavailable
from backend.app.schemas.models import WSTranscriptPartial
from backend.app.schemas.models import AudioChunk, Speaker, SpeechBatch, TranscriptSegment
logger = logging.getLogger(__name__)
_FRAME_MS = 20
DEFAULT_END_SILENCE_MS = 650
_LEADING_AUDIO_BYTES = 160 * BYTES_PER_MS
_TRAILING_AUDIO_MS = 160
DEFAULT_WINDOW_MS = 8000
_PARTIAL_MIN_MS = 1000
_PARTIAL_INTERVAL_MS = 750


# Standalone subtitle credits can recur in Whisper output during pauses.
_SUBTITLE_CREDIT = re.compile(
    r"(?:редактор|корректор)\s+субтитров\s*[:–—-]?\s*"
    r"(?:[а-яё]\.\s*){1,2}[а-яё][а-яё-]{1,40}[.!]?",
    re.IGNORECASE,
)


def _is_voiced(pcm: bytes) -> bool:
    samples = array("h", pcm)
    if sys.byteorder == "big":
        samples.byteswap()
    return sum(sample * sample for sample in samples) >= len(samples) * VOICE_RMS**2


def audio_levels(audio) -> tuple[float, float, float]:
    """RMS, peak (dBFS) and clipped sample percentage for normalized PCM."""
    import numpy as np

    rms = float(np.sqrt(np.mean(audio * audio)))
    peak = float(np.max(np.abs(audio)))
    clipped_pct = float(np.mean(np.abs(audio) >= 32760 / 32768)) * 100
    return (
        20 * float(np.log10(max(rms, 1e-6))),
        20 * float(np.log10(max(peak, 1e-6))),
        clipped_pct,
    )


def decoder_options(beam_size: int, hotwords: str | None) -> dict:
    options = {
        "language": "ru",
        "task": "transcribe",
        "beam_size": beam_size,
        "best_of": 1,
        "temperature": 0.0,
        "condition_on_previous_text": False,
        "repetition_penalty": 1.15,
        "vad_filter": True,
        "vad_parameters": {
            "threshold": 0.5,
            "min_speech_duration_ms": 100,
            "min_silence_duration_ms": 300,
            "speech_pad_ms": 160,
        },
        "no_speech_threshold": 0.6,
        "log_prob_threshold": -1.0,
        "compression_ratio_threshold": 2.4,
    }
    if hotwords:
        options["hotwords"] = hotwords
    return options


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
    partial_start_ms: int = -1
    partial_end_ms: int = -1
    window_ms: int = DEFAULT_WINDOW_MS
    end_silence_ms: int = DEFAULT_END_SILENCE_MS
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
                frame_ms = min(frame_ms, self.start_ms + self.window_ms - frame_start)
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
            if silence_ms >= self.end_silence_ms or window_ms >= self.window_ms:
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

    def __init__(
        self, model: str, *, device: str, compute_type: str,
        beam_size: int = 5, hotwords: str | None = None,
        window_ms: int = DEFAULT_WINDOW_MS, end_silence_ms: int = DEFAULT_END_SILENCE_MS,
        cpu_fallback: bool = False,
    ):
        if not 1000 <= window_ms <= 10000 or not 300 <= end_silence_ms <= 1500:
            raise ValueError("Invalid speech window or end silence")
        self._model_name_or_path = model
        self._device = device
        self._compute_type = compute_type
        self._beam_size = beam_size
        self._hotwords = hotwords
        self._window_ms = window_ms
        self._end_silence_ms = end_silence_ms
        self._model = None
        self._model_lock = Lock()
        self._operations = asyncio.Lock()
        self._calls: dict[UUID, dict[Speaker, _Channel]] = {}
        self._gpu_warmed_up = False
        self._cpu_fallback = cpu_fallback
        self._fallback_active = False

    @property
    def device(self) -> str:
        return self._device

    @property
    def fallback_active(self) -> bool:
        return self._fallback_active

    async def warmup(self) -> None:
        try:
            await asyncio.to_thread(self._load_model)
            if self._device == "cuda":
                await asyncio.to_thread(self._warmup_inference)
        except Exception:
            if self._device != "cuda" or not self._cpu_fallback:
                raise
            logger.exception("CUDA Whisper initialization failed; retrying on CPU with int8")
            await asyncio.to_thread(self._fallback_after_warmup)

    def _fallback_after_warmup(self) -> None:
        with self._model_lock:
            if self._device == "cuda":
                self._switch_to_cpu_locked()
            elif self._model is None:
                self._load_model_locked()

    def _load_model(self) -> None:
        with self._model_lock:
            self._load_model_locked()

    def _load_model_locked(self) -> None:
        if self._model is None:
            try:
                from faster_whisper import WhisperModel

                self._model = WhisperModel(
                    self._model_name_or_path, device=self._device, compute_type=self._compute_type
                )
            except Exception as exc:
                raise AIUnavailable("Unable to load the Faster Whisper model") from exc

    def _switch_to_cpu_locked(self) -> None:
        self._model = None
        self._device = "cpu"
        self._compute_type = "int8"
        self._fallback_active = True
        self._load_model_locked()

    def _recognize_locked(self, audio, *, preview: bool):
        options = decoder_options(1 if preview else self._beam_size, self._hotwords)
        try:
            recognized, _ = self._model.transcribe(audio, **options)
            return list(recognized)
        except Exception:
            if self._device != "cuda" or not self._cpu_fallback:
                raise
            logger.warning("CUDA Whisper inference failed; retrying the same audio window on CPU")
            self._switch_to_cpu_locked()
            recognized, _ = self._model.transcribe(audio, **options)
            return list(recognized)
    def _warmup_inference(self) -> None:
        with self._model_lock:
            if self._gpu_warmed_up:
                return

            import numpy as np

            audio = np.zeros(16000, dtype=np.float32)

            segments, _ = self._model.transcribe(
                audio,
                language="ru",
                beam_size=1,
                temperature=0.0,
                vad_filter=False,
                condition_on_previous_text=False,
            )

            list(segments)

            self._gpu_warmed_up = True

    async def open(self, call_id: UUID) -> None:
        async with self._operations:
            if call_id in self._calls:
                raise ValueError("Speech call is already open")
            await self.warmup()
            self._calls[call_id] = {
                "caller": _Channel(window_ms=self._window_ms, end_silence_ms=self._end_silence_ms),
                "dispatcher": _Channel(window_ms=self._window_ms, end_silence_ms=self._end_silence_ms,
                                       acoustics=DispatcherAcoustics()),
            }


    async def push(self, chunk: AudioChunk) -> list[SpeechBatch]:
        async with self._operations:
            channels = self._require_call(chunk.call_id)
            active = channels[chunk.speaker]
            next_seq = len(active.accepted)

            if chunk.seq > next_seq:
                raise ValueError("AUDIO_SEQ_GAP")

            pcm = base64.b64decode(
                chunk.pcm_s16le_b64,
                validate=True,
            )

            signature = (
                chunk.start_ms,
                sha256(pcm).digest(),
            )

            if chunk.seq < next_seq:
                if active.accepted[chunk.seq] != signature:
                    raise ValueError("AUDIO_SEQ_CONFLICT")
                return []

            if chunk.start_ms < active.end_ms:
                raise ValueError(
                    "Speech channel chunks must not overlap"
                )

            candidate = replace(
                active,
                pcm=active.pcm.copy(),
            )

            windows = candidate.append(
                pcm,
                chunk.start_ms,
            )

            batches = await self._batches(
                chunk.call_id,
                [
                    (chunk.speaker, window)
                    for window in windows
                ],
            )

            if candidate.acoustics is not None:
                segments = (
                    batches[0].final_segments
                    if batches else []
                )

                candidate.acoustics, update = (
                    await candidate.acoustics.advance(
                        pcm,
                        chunk.start_ms,
                        segments,
                    )
                )

                if update is not None:
                    if batches:
                        batches[0].dispatcher_acoustics = update
                    else:
                        batches = [
                            SpeechBatch(
                                call_id=chunk.call_id,
                                dispatcher_acoustics=update,
                            )
                        ]

            candidate.accepted.append(signature)
            channels[chunk.speaker] = candidate

            return batches

    async def preview(
        self,
        call_id: UUID,
        speaker: Speaker,
        *,
        allow_inference: bool = True,
    ) -> WSTranscriptPartial | None:
        async with self._operations:
            channels = self._require_call(call_id)
            channel = channels[speaker]

            if channel.partial_start_ms != -1 and (
                not channel.pcm or channel.partial_start_ms != channel.start_ms
            ):
                closed_start = channel.partial_start_ms
                channel.partial_start_ms = -1
                channel.partial_end_ms = -1
                return WSTranscriptPartial(call_id=call_id, speaker=speaker, start_ms=closed_start)

            duration_ms = len(channel.pcm) // BYTES_PER_MS
            if not allow_inference or self._fallback_active or duration_ms < _PARTIAL_MIN_MS:
                return None
            end_ms = channel.start_ms + duration_ms
            if channel.partial_end_ms != -1 and end_ms - channel.partial_end_ms < _PARTIAL_INTERVAL_MS:
                return None

            window = _Window(channel.start_ms, bytes(channel.pcm))
            segments = await asyncio.to_thread(
                self._transcribe,
                call_id,
                speaker,
                window,
                preview=True,
            )

            text = " ".join(
                segment.text for segment in segments
            ).strip()[:4000]

            channel.partial_start_ms = window.start_ms
            channel.partial_end_ms = window.end_ms

            if not text:
                return None

            return WSTranscriptPartial(
                call_id=call_id,
                speaker=speaker,
                start_ms=window.start_ms,
                text=text,
            )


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

    def _transcribe(self, call_id: UUID, speaker: Speaker, window: _Window, *, preview: bool = False) -> list[TranscriptSegment]:
        started = time.perf_counter()
        with self._model_lock:
            try:
                import numpy as np

                audio = np.frombuffer(window.pcm, dtype="<i2").astype(np.float32) / 32768
                recognized = self._recognize_locked(audio, preview=preview)
                segments = []
                next_start = window.start_ms
                window_end = window.end_ms
                dropped = 0
                for result in recognized:
                    # At temperature 0 Whisper does not retry a suspect decode.
                    # Preserve confidently spoken repetitions, even if their text compresses well.
                    if getattr(result, "avg_logprob", 0.0) < -1.0 and (
                        getattr(result, "compression_ratio", 0.0) > 2.4
                        or getattr(result, "no_speech_prob", 0.0) > 0.6
                    ):
                        dropped += 1
                        continue
                    start_ms = max(next_start, window.start_ms + round(result.start * 1000))
                    end_ms = min(window_end, window.start_ms + round(result.end * 1000))
                    text = result.text.strip()
                    if text.casefold().rstrip(".! ") == "продолжение следует" and (
                        getattr(result, "no_speech_prob", 0.0) > 0.6
                        or getattr(result, "avg_logprob", 0.0) < -1.0
                    ):
                        dropped += 1
                        continue
                    if _SUBTITLE_CREDIT.fullmatch(text):
                        dropped += 1
                        continue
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
                elapsed = time.perf_counter() - started
                audio_duration = (window.end_ms - window.start_ms) / 1000
                rms_dbfs, peak_dbfs, clipped_pct = audio_levels(audio)
                logger.info(
                    "ASR speaker=%s device=%s audio=%.2fs processing=%.3fs "
                    "rtf=%.3f segments=%d dropped=%d rms_dbfs=%.1f peak_dbfs=%.1f clipped_pct=%.2f",
                    speaker, self._device, audio_duration, elapsed,
                    elapsed / max(audio_duration, 0.001), len(segments), dropped,
                    rms_dbfs, peak_dbfs, clipped_pct,
                )
                return segments
            except Exception as exc:
                raise AIUnavailable("Faster Whisper transcription failed") from exc
