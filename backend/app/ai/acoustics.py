"""Bounded acoustic windows for the dispatcher channel."""

import asyncio
from dataclasses import dataclass, replace
from math import log10
from statistics import median

from backend.app.schemas.models import AcousticFeatures, AcousticUpdate, TranscriptSegment


WINDOW_MS = 30_000
STEP_MS = 10_000
MIN_VOICED_SECONDS = 5
SAMPLES_PER_MS = 16
BYTES_PER_MS = SAMPLES_PER_MS * 2
VOICE_RMS = 180


@dataclass(frozen=True)
class DispatcherAcoustics:
    end_ms: int = 0
    last_report_ms: int = 0
    chunks: tuple[tuple[int, bytes], ...] = ()
    segments: tuple[TranscriptSegment, ...] = ()

    async def advance(
        self, pcm: bytes, start_ms: int, segments: list[TranscriptSegment],
    ) -> tuple["DispatcherAcoustics", AcousticUpdate | None]:
        history = self if self.end_ms == start_ms else DispatcherAcoustics(last_report_ms=start_ms)
        end_ms = start_ms + len(pcm) // BYTES_PER_MS
        window_start = end_ms - WINDOW_MS
        chunks = tuple(
            (start, data) for start, data in history.chunks
            if start + len(data) // BYTES_PER_MS > window_start
        ) + ((start_ms, pcm),)
        transcript = tuple(
            segment for segment in (*history.segments, *segments) if segment.end_ms > window_start
        )
        state = replace(history, end_ms=end_ms, chunks=chunks, segments=transcript)
        if chunks[0][0] > window_start or end_ms - history.last_report_ms < STEP_MS:
            return state, None

        first_offset = (window_start - chunks[0][0]) * BYTES_PER_MS
        audio = b"".join(data for _, data in chunks)[first_offset:]
        features = await asyncio.to_thread(_measure, audio, window_start, end_ms, transcript)
        return replace(state, last_report_ms=end_ms), AcousticUpdate(features=features)


def _measure(pcm: bytes, start_ms: int, end_ms: int, transcript: tuple[TranscriptSegment, ...]) -> AcousticFeatures:
    import numpy as np

    samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32)
    frames = samples.reshape(-1, 20 * SAMPLES_PER_MS)
    rms_power = np.mean(frames * frames, axis=1)
    voice = rms_power >= VOICE_RMS**2
    voiced_seconds = float(voice.sum()) * 0.02
    if not voiced_seconds:
        return AcousticFeatures(window_start_ms=start_ms, window_end_ms=end_ms, voiced_seconds=0, quality="unavailable")

    # Estimate pitch on 40 ms blocks every 200 ms, after reducing the sample rate to 4 kHz.
    blocks = samples.reshape(-1, 40 * SAMPLES_PER_MS)[::5]
    pitch = []
    for block in blocks:
        signal = block.reshape(-1, 4).mean(axis=1)
        signal -= signal.mean()
        correlation = np.correlate(signal, signal, mode="full")[len(signal) - 1:]
        if correlation[0] == 0 or np.sqrt(correlation[0] / len(signal)) < VOICE_RMS:
            continue
        peaks = [lag for lag in range(8, 58) if correlation[lag - 1] < correlation[lag] >= correlation[lag + 1]]
        strongest = max((correlation[lag] for lag in peaks), default=0)
        for lag in peaks:
            if correlation[lag] >= max(0.62 * correlation[0], 0.90 * strongest):
                pitch.append(4000 / lag)
                break

    good = voiced_seconds >= MIN_VOICED_SECONDS and len(pitch) >= 5 and np.mean(np.abs(samples) >= 32760) < 0.01
    if not good:
        return AcousticFeatures(
            window_start_ms=start_ms, window_end_ms=end_ms, voiced_seconds=voiced_seconds, quality="low",
        )

    words = [
        word for segment in transcript if start_ms <= segment.start_ms and segment.end_ms <= end_ms
        for word in segment.text.split()
    ]
    return AcousticFeatures(
        window_start_ms=start_ms, window_end_ms=end_ms, voiced_seconds=voiced_seconds,
        speech_rate_wpm=len(words) * 60_000 / WINDOW_MS if words else None,
        pitch_median_hz=round(median(pitch), 1),
        rms_dbfs=round(10 * log10(float(rms_power.mean()) / 32768**2), 2),
        pause_ratio=round(1 - voiced_seconds * 1000 / WINDOW_MS, 3),
        quality="good",
    )
