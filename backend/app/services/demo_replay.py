"""Read two synchronized synthetic WAV tracks as existing AudioChunk DTOs."""
import base64
from contextlib import ExitStack
from pathlib import Path
from typing import Iterator
from uuid import UUID
import wave

from backend.app.schemas.models import AudioChunk

RATE = 16000
MAX_SECONDS = 720


def _validate(track: wave.Wave_read) -> int:
    if (track.getnchannels(), track.getsampwidth(), track.getframerate(), track.getcomptype()) != (1, 2, RATE, "NONE"):
        raise ValueError("Expected uncompressed mono PCM16 WAV at 16000 Hz")
    frames = track.getnframes()
    if not 320 <= frames <= RATE * MAX_SECONDS or frames % 16:
        raise ValueError("Track must be 20 ms to 12 minutes, in whole milliseconds")
    return frames


def iter_audio_chunks(call_id: UUID, caller: Path, dispatcher: Path, *, chunk_ms: int = 250) -> Iterator[AudioChunk]:
    """Yield caller and dispatcher in timestamp order; no audio header in payload.

    Tracks must have identical duration, with silence where a speaker is inactive.
    A final short remainder is merged into the previous chunk if needed.
    Only use trusted synthetic local files, not paths provided by network clients.
    """
    if type(chunk_ms) is not int or not 20 <= chunk_ms <= 980:
        raise ValueError("chunk_ms must be an integer from 20 to 980")
    with ExitStack() as stack:
        tracks = [(speaker, stack.enter_context(wave.open(str(path), "rb")))
                  for speaker, path in (("caller", caller), ("dispatcher", dispatcher))]
        durations = [_validate(track) for _, track in tracks]
        if durations[0] != durations[1]:
            raise ValueError("Tracks must have equal duration")
        total = durations[0]
        position = seq = 0
        while position < total:
            size = min(chunk_ms * 16, total - position)
            if 0 < total - position - size < 320:
                size = total - position
            for speaker, track in tracks:
                raw = track.readframes(size)
                if len(raw) != size * 2:
                    raise ValueError("Truncated WAV recording")
                yield AudioChunk(call_id=call_id, speaker=speaker, seq=seq,
                                 start_ms=position // 16,
                                 pcm_s16le_b64=base64.b64encode(raw).decode("ascii"))
            position += size
            seq += 1
