"""Replay the synthetic call through SpeechPort and report recognition and latency."""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import re
import subprocess
import sys
import wave
from collections.abc import Callable, Sequence
from contextlib import ExitStack, suppress
from importlib.metadata import version
from pathlib import Path
from statistics import median
from time import perf_counter
from uuid import uuid4

import psutil
from pydantic import BaseModel

from backend.app.ai.ports import SpeechPort
from backend.app.ai.speech import FasterWhisperSpeech
from backend.app.schemas.models import AudioChunk, Speaker, SpeechBatch, TranscriptSegment


DEMO = Path(__file__).resolve().parents[3] / "demo"
SPEAKERS: tuple[Speaker, ...] = ("dispatcher", "caller")
SAMPLE_RATE = 16_000
CHUNK_MS = 500


class ReferenceTurn(BaseModel):
    speaker: Speaker
    start_ms: int
    end_ms: int
    text: str


class ObservedSegment(BaseModel):
    segment: TranscriptSegment
    received_ms: float


class ReplayResult(BaseModel):
    first_segment_ms: float | None
    reference_turns_with_text: int
    unmatched_segments: int
    median_final_delay_ms: float | None
    max_final_delay_ms: float | None
    word_error_rate: dict[Speaker, float]
    segments: list[ObservedSegment]


class ResourceUsage(BaseModel):
    initial_rss_mib: float
    peak_rss_mib: float
    initial_gpu_memory_mib: int | None = None
    peak_gpu_memory_mib: int | None = None
    peak_gpu_utilization_pct: int | None = None
    average_process_cpu_pct: float | None = None


def load_reference() -> list[ReferenceTurn]:
    scenario = (DEMO / "scenarios" / "first-call.md").read_text(encoding="utf-8")
    rows = re.findall(r"^\| (\d+) \| (\d+) \| `(caller|dispatcher)` \| ([^|]+) \|$", scenario, re.M)
    if {row[2] for row in rows} != set(SPEAKERS):
        raise ValueError("Expected reference turns for both speakers in demo/scenarios/first-call.md")
    return [
        ReferenceTurn(start_ms=int(start), end_ms=int(end), speaker=speaker, text=text)
        for start, end, speaker, text in rows
    ]


def words(text: str) -> list[str]:
    return re.findall(r"\w+", text.casefold().replace("ё", "е"))


def word_error_rate(reference: list[str], hypothesis: list[str]) -> float:
    previous = list(range(len(hypothesis) + 1))
    for row, expected in enumerate(reference, start=1):
        current = [row]
        for column, actual in enumerate(hypothesis, start=1):
            current.append(min(previous[column] + 1, current[-1] + 1,
                               previous[column - 1] + (expected != actual)))
        previous = current
    return round(previous[-1] / len(reference), 4)


def assess_replay(reference: list[ReferenceTurn], observed: list[ObservedSegment]) -> ReplayResult:
    received_by_turn: dict[int, float] = {}
    unmatched = 0
    for item in observed:
        segment = item.segment
        overlaps = [
            (min(turn.end_ms, segment.end_ms) - max(turn.start_ms, segment.start_ms), index)
            for index, turn in enumerate(reference) if turn.speaker == segment.speaker
        ]
        overlap, index = max(overlaps, default=(0, 0))
        if overlap <= 0:
            unmatched += 1
            continue
        received_by_turn[index] = max(item.received_ms, received_by_turn.get(index, 0))

    delays = [received - reference[index].end_ms for index, received in received_by_turn.items()]
    ordered = sorted(observed, key=lambda item: (item.segment.start_ms, item.segment.id))
    errors = {
        speaker: word_error_rate(
            words(" ".join(turn.text for turn in reference if turn.speaker == speaker)),
            words(" ".join(item.segment.text for item in ordered if item.segment.speaker == speaker)),
        )
        for speaker in SPEAKERS
    }
    return ReplayResult(
        first_segment_ms=min((item.received_ms for item in observed), default=None),
        reference_turns_with_text=len(received_by_turn),
        unmatched_segments=unmatched,
        median_final_delay_ms=round(median(delays), 1) if delays else None,
        max_final_delay_ms=round(max(delays), 1) if delays else None,
        word_error_rate=errors,
        segments=ordered,
    )


async def replay(
    port: SpeechPort, *, on_batch: Callable[[SpeechBatch], None] | None = None, silence_tail_ms: int = 0,
) -> list[ObservedSegment]:
    if silence_tail_ms < 0 or silence_tail_ms % CHUNK_MS:
        raise ValueError("Silence tail must consist of whole 500 ms chunks")
    call_id = uuid4()
    observed: list[ObservedSegment] = []
    chunk_frames = SAMPLE_RATE * CHUNK_MS // 1000

    with ExitStack() as stack:
        tracks = {
            speaker: stack.enter_context(wave.open(str(DEMO / "audio" / f"first-call-{speaker}.wav"), "rb"))
            for speaker in SPEAKERS
        }
        for track in tracks.values():
            if (track.getnchannels(), track.getsampwidth(), track.getframerate()) != (1, 2, SAMPLE_RATE):
                raise ValueError("Expected 16 kHz mono PCM s16le WAV")
        lengths = {track.getnframes() for track in tracks.values()}
        if len(lengths) != 1 or (total_frames := lengths.pop()) % chunk_frames:
            raise ValueError("Expected equal duration WAVs made up of 500 ms chunks")

        await port.open(call_id)
        started = perf_counter()

        def record(batches: Sequence[SpeechBatch]) -> None:
            received_ms = round((perf_counter() - started) * 1000, 1)
            for batch in batches:
                if on_batch is not None:
                    on_batch(batch)
                observed.extend(
                    ObservedSegment(segment=segment, received_ms=received_ms)
                    for segment in batch.final_segments
                )

        try:
            track_chunks = total_frames // chunk_frames
            for seq in range(track_chunks + silence_tail_ms // CHUNK_MS):
                start_ms = seq * CHUNK_MS
                await asyncio.sleep(max(0, started + (start_ms + CHUNK_MS) / 1000 - perf_counter()))
                for speaker, track in tracks.items():
                    pcm = track.readframes(chunk_frames) if seq < track_chunks else bytes(2 * chunk_frames)
                    chunk = AudioChunk(
                        call_id=call_id,
                        speaker=speaker,
                        seq=seq,
                        start_ms=start_ms,
                        pcm_s16le_b64=base64.b64encode(pcm).decode("ascii"),
                    )
                    record(await port.push(chunk))
            record(await port.flush(call_id))
        finally:
            await port.close(call_id)
    return observed


def read_gpu() -> tuple[int, int] | None:
    try:
        output = subprocess.run(
            ["nvidia-smi", "--id=0", "--query-gpu=memory.used,utilization.gpu",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, check=True, timeout=2,
        ).stdout
        memory, utilization = output.split(",")
        return int(memory), int(utilization)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


async def sample_resources(process: psutil.Process, usage: ResourceUsage, cuda: bool) -> None:
    while True:
        usage.peak_rss_mib = max(usage.peak_rss_mib, process.memory_info().rss / 2**20)
        if cuda and (sample := await asyncio.to_thread(read_gpu)) is not None:
            memory, utilization = sample
            usage.peak_gpu_memory_mib = max(usage.peak_gpu_memory_mib or 0, memory)
            usage.peak_gpu_utilization_pct = max(usage.peak_gpu_utilization_pct or 0, utilization)
        await asyncio.sleep(0.25)


async def benchmark(args: argparse.Namespace) -> None:
    print(f"Loading model {args.model!r} on {args.device}. The first run may download weights.",
          file=sys.stderr, flush=True)
    reference = load_reference()
    cuda = args.device == "cuda"
    initial_gpu = await asyncio.to_thread(read_gpu) if cuda else None
    process = psutil.Process()
    rss_mib = process.memory_info().rss / 2**20
    usage = ResourceUsage(
        initial_rss_mib=rss_mib,
        peak_rss_mib=rss_mib,
        initial_gpu_memory_mib=initial_gpu[0] if initial_gpu else None,
    )
    monitor = asyncio.create_task(sample_resources(process, usage, cuda))
    results = []
    started = perf_counter()
    cpu_before = process.cpu_times()
    try:
        port = FasterWhisperSpeech(args.model, device=args.device, compute_type=args.compute_type)
        await port.warmup()
        model_load_ms = round((perf_counter() - started) * 1000, 1)
        for run in range(1, args.runs + 1):
            print(f"Replaying the two WAV tracks ({run}/{args.runs}).", file=sys.stderr, flush=True)
            results.append(assess_replay(reference, await replay(port)))
    finally:
        monitor.cancel()
        with suppress(asyncio.CancelledError):
            await monitor

    cpu_after = process.cpu_times()
    cpu_seconds = cpu_after.user - cpu_before.user + cpu_after.system - cpu_before.system
    usage.average_process_cpu_pct = round(100 * cpu_seconds / (perf_counter() - started), 1)
    usage.initial_rss_mib = round(usage.initial_rss_mib, 1)
    usage.peak_rss_mib = round(usage.peak_rss_mib, 1)
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps({
        "model": args.model,
        "device": args.device,
        "compute_type": args.compute_type,
        "faster_whisper": version("faster-whisper"),
        "ctranslate2": version("ctranslate2"),
        "model_load_ms": model_load_ms,
        "reference_turns": len(reference),
        "resources": usage.model_dump(),
        "runs": [result.model_dump(mode="json") for result in results],
    }, ensure_ascii=False, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default="small", help="Faster Whisper model ID or local model directory")
    parser.add_argument("--device", choices=("cuda", "cpu"), default="cuda")
    parser.add_argument("--compute-type", help="Defaults to int8_float16 for CUDA, int8 for CPU")
    parser.add_argument("--runs", type=int, default=2)
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("--runs must be at least 1")
    args.compute_type = args.compute_type or ("int8_float16" if args.device == "cuda" else "int8")
    asyncio.run(benchmark(args))


if __name__ == "__main__":
    main()
