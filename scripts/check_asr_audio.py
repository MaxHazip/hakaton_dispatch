"""Compare local-file recognition with the live ASR segmentation pipeline."""

import argparse
import asyncio
import base64
import wave
from pathlib import Path
from time import perf_counter
from uuid import uuid4

import numpy as np

from backend.app.ai.speech import FasterWhisperSpeech, audio_levels, decoder_options
from backend.app.schemas.models import AudioChunk


def load_pcm(path: Path) -> bytes:
    with wave.open(str(path), "rb") as recording:
        if (recording.getnchannels(), recording.getsampwidth(), recording.getframerate()) != (1, 2, 16000):
            raise ValueError("Record 16 kHz mono PCM signed 16-bit WAV")
        if not 0 < recording.getnframes() <= 120 * 16000:
            raise ValueError("Use a recording up to 120 seconds")
        pcm = recording.readframes(recording.getnframes())
        if len(pcm) != recording.getnframes() * 2:
            raise ValueError("Incomplete PCM recording")
        return pcm


async def stream_recording(pcm: bytes, port: FasterWhisperSpeech) -> None:
    call_id = uuid4()
    await port.open(call_id)

    def show(batches):
        for batch in batches:
            for segment in batch.final_segments:
                print(f"[{segment.start_ms / 1000:.2f}–{segment.end_ms / 1000:.2f}] {segment.text}")

    try:
        for seq, offset in enumerate(range(0, len(pcm), 8000)):
            block = pcm[offset:offset + 8000]
            padded_length = max(640, (len(block) + 31) // 32 * 32)
            show(await port.push(AudioChunk(
                call_id=call_id,
                speaker="caller",
                seq=seq,
                start_ms=offset // 32,
                pcm_s16le_b64=base64.b64encode(block.ljust(padded_length, b"\0")).decode("ascii"),
            )))
        show(await port.flush(call_id))
    finally:
        await port.close(call_id)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recording", type=Path, help="Synthetic microphone recording, 16 kHz mono PCM WAV")
    parser.add_argument("--streaming", action="store_true", help="Use the same chunks and decoder as live calls")
    parser.add_argument("--model", type=Path, help="Override ASR_MODEL_PATH with a local model directory")
    args = parser.parse_args()

    from backend.app.core.config import settings

    model_path = args.model or settings.ASR_MODEL_PATH
    if model_path is None or not model_path.is_dir():
        parser.error("Set ASR_MODEL_PATH or --model to an existing local model directory")
    pcm = load_pcm(args.recording)
    audio = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768
    rms, peak, clipped = audio_levels(audio)
    print(f"Model: {model_path.resolve()} ({settings.ASR_DEVICE}, {settings.ASR_COMPUTE_TYPE})")
    print(f"Audio: {len(audio) / 16000:.2f}s | RMS {rms:.1f} dBFS | peak {peak:.1f} dBFS | clipped {clipped:.2f}%")
    print(f"Hotwords: {'configured' if settings.ASR_HOTWORDS else 'none'}")
    started = perf_counter()

    if args.streaming:
        port = FasterWhisperSpeech(
            str(model_path.resolve()), device=settings.ASR_DEVICE, compute_type=settings.ASR_COMPUTE_TYPE,
            beam_size=settings.ASR_BEAM_SIZE, hotwords=settings.ASR_HOTWORDS,
            window_ms=settings.ASR_WINDOW_MS, end_silence_ms=settings.ASR_END_SILENCE_MS,
        )
        print(f"Streaming: window {settings.ASR_WINDOW_MS} ms, pause {settings.ASR_END_SILENCE_MS} ms")
        asyncio.run(stream_recording(pcm, port))
    else:
        from faster_whisper import WhisperModel

        print("Whole-recording decoder (raw model output)")
        model = WhisperModel(
            str(model_path.resolve()), device=settings.ASR_DEVICE,
            compute_type=settings.ASR_COMPUTE_TYPE, local_files_only=True,
        )
        segments, _ = model.transcribe(audio, **decoder_options(settings.ASR_BEAM_SIZE, settings.ASR_HOTWORDS))
        for segment in segments:
            print(f"[{segment.start:.2f}–{segment.end:.2f}] {segment.text}")
    print(f"Elapsed including model load: {perf_counter() - started:.2f}s")


if __name__ == "__main__":
    main()
