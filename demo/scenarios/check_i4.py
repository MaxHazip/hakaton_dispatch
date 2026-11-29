"""Exercise both AI paths on the same synthetic two-channel call."""

import argparse
import asyncio
import json
from pathlib import Path
from time import perf_counter
from uuid import uuid4

from backend.app.ai.benchmark_speech import assess_replay, load_reference, replay
from backend.app.ai.speech import FasterWhisperSpeech
from backend.app.ai.stress import ExperimentalStress
from backend.app.ai.triage import create_local_triage
from backend.app.ai.triage_models import LocalOllama
from backend.app.schemas.models import Baseline, SpeechBatch, StressInput, TranscriptSegment, TriageInput
from demo.scenarios.check_i3 import verify_triage
from demo.scenarios.evaluate_i2 import HERE, read_fixtures


SILENCE_TAIL_MS = 1000


async def check(args):
    _, cases = read_fixtures()
    demo = next(case for case in cases if case["split"] == "demo")
    speech = FasterWhisperSpeech(str(args.asr_model), device="cuda", compute_type="int8_float16")
    triage = create_local_triage(HERE / "rag-corpus.v1.json", args.e5_dir, ollama_url=args.ollama_url)
    await speech.warmup()
    await asyncio.to_thread(LocalOllama(args.ollama_url, timeout_seconds=30).extract, [TranscriptSegment(
        id=uuid4(), speaker="caller", start_ms=0, end_ms=1000, text="Проверка учебного стенда.",
    )])

    call_ids = set()
    acoustics = []

    def collect(batch: SpeechBatch):
        call_ids.add(batch.call_id)
        if batch.dispatcher_acoustics is not None:
            assert batch.dispatcher_acoustics.speaker == "dispatcher"
            acoustics.append(batch.dispatcher_acoustics.features)

    observed = await replay(speech, on_batch=collect, silence_tail_ms=SILENCE_TAIL_MS)
    recognition = assess_replay(load_reference(), observed)
    assert recognition.reference_turns_with_text == 8 and recognition.unmatched_segments == 0
    call_id, = call_ids
    window, = acoustics
    assert (window.window_start_ms, window.window_end_ms) == (0, 30_000)
    assert window.quality == "good" and window.pitch_median_hz is not None

    call = TriageInput.model_validate({**demo["input"], "call_id": call_id,
                                     "transcript": [item.segment for item in observed],
                                     "transcript_revision": len(observed), "input_revision": len(observed)})
    start = perf_counter()
    triage_result = await triage.analyze(call)
    triage_ms = round((perf_counter() - start) * 1000, 1)
    verify_triage(triage_result, call, demo, same_turn_ids=False)

    stress_input = StressInput.model_validate_json(
        (HERE.parents[1] / "contracts" / "examples" / "stress-input.json").read_bytes()
    )
    stress_input.acoustics = window
    stress_input.workload.active_call_seconds = window.window_end_ms // 1000
    stress_input.workload.shift_elapsed_seconds = 3600
    stress = ExperimentalStress()
    workload_only = await stress.analyze(stress_input)
    assert workload_only.status == "ready" and any(factor.code == "workload_only" for factor in workload_only.factors)
    # Exercise comparison with a synthetic baseline. The real dispatcher baseline is not part of the fixture.
    stress_input.baseline = Baseline(sample_seconds=60, speech_rate_wpm=20, pitch_median_hz=120, pause_ratio=0.4)
    start = perf_counter()
    comparison = await stress.analyze(stress_input)
    stress_ms = round((perf_counter() - start) * 1000, 1)
    assert comparison.status == "ready" and comparison.quality == "good"
    assert any("above_baseline" in factor.code for factor in comparison.factors)
    print(json.dumps({
        "fixture": demo["id"], "added_silence_ms": SILENCE_TAIL_MS, "synthetic_baseline": True,
        "recognition": recognition.model_dump(mode="json", exclude={"segments"}),
        "triage": {"facts": len(triage_result.facts), "questions": len(triage_result.questions),
                   "priority": triage_result.suggestion.priority, "analysis_ms": triage_ms},
        "dispatcher_acoustics": window.model_dump(mode="json"),
        "stress": {"workload_only_score": workload_only.score, "comparison_score": comparison.score,
                   "comparison_zone": comparison.zone, "analysis_ms": stress_ms,
                   "comparison_factors": [factor.code for factor in comparison.factors]},
    }, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--e5-dir", type=Path, required=True)
    parser.add_argument("--asr-model", type=Path, required=True)
    parser.add_argument("--ollama-url", default="http://127.0.0.1:11434")
    asyncio.run(check(parser.parse_args()))
