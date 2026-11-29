"""Check both I3 adapters with local models and only synthetic fixtures."""

import argparse
import asyncio
import json
from pathlib import Path
from time import perf_counter
from uuid import uuid4

from backend.app.ai.benchmark_speech import replay
from backend.app.ai.speech import FasterWhisperSpeech
from backend.app.ai.stress import ExperimentalStress
from backend.app.ai.triage import create_local_triage
from backend.app.ai.triage_models import LocalOllama
from backend.app.schemas.models import StressInput, TranscriptSegment, TriageInput, TriageOutput
from demo.scenarios.evaluate_i2 import HERE, read_fixtures


def verify_triage(result: TriageOutput, call: TriageInput, case, *, same_turn_ids: bool):
    assert result.call_id == call.call_id
    assert result.based_on_input_revision == call.input_revision
    assert result.based_on_transcript_revision == call.transcript_revision
    assert result.suggestion.status == "insufficient_data" and result.suggestion.priority is None, result
    assert [question.id for question in result.questions] == case["expected_question_ids"], result
    caller_ids = {str(turn.id) for turn in call.transcript if turn.speaker == "caller"}
    observed = {fact.code: fact.model_dump(mode="json") for fact in result.facts}
    expected = {fact["code"]: fact for fact in case["expected_facts"] if fact["status"] == "known"}
    assert observed.keys() == expected.keys(), (case["id"], observed, expected)
    for code, fact in observed.items():
        assert all(fact[key] == expected[code][key] for key in ("status", "value", "unit")), (case["id"], fact)
        assert fact["evidence_segment_ids"] and set(fact["evidence_segment_ids"]) <= caller_ids
        if same_turn_ids:
            assert set(fact["evidence_segment_ids"]) == set(expected[code]["evidence_segment_ids"])


async def check(args):
    _, cases = read_fixtures()
    triage = create_local_triage(HERE / "rag-corpus.v1.json", args.e5_dir, ollama_url=args.ollama_url)
    speech = FasterWhisperSpeech(str(args.asr_model), device="cuda", compute_type="int8_float16")
    await speech.warmup()
    await asyncio.to_thread(LocalOllama(args.ollama_url, timeout_seconds=30).extract, [TranscriptSegment(
        id=uuid4(), speaker="caller", start_ms=0, end_ms=1000, text="Алло. Проверка учебного стенда.",
    )])

    async def check_cases():
        findings = []
        for case in cases:
            call = TriageInput.model_validate(case["input"])
            started = perf_counter()
            result = await triage.analyze(call)
            elapsed = round((perf_counter() - started) * 1000, 1)
            verify_triage(result, call, case, same_turn_ids=True)
            findings.append({"case": case["id"], "facts": len(result.facts), "questions": len(result.questions),
                             "status": result.suggestion.status, "analysis_ms": elapsed})
        return findings

    playback, findings = await asyncio.gather(replay(speech), check_cases())
    demo = next(case for case in cases if case["split"] == "demo")
    live = TriageInput.model_validate({**demo["input"], "transcript": [item.segment for item in playback],
                                       "transcript_revision": len(playback), "input_revision": len(playback)})
    started = perf_counter()
    triage_result = await triage.analyze(live)
    replay_analysis_ms = round((perf_counter() - started) * 1000, 1)
    verify_triage(triage_result, live, demo, same_turn_ids=False)

    stress_input = StressInput.model_validate_json(
        (HERE.parents[1] / "contracts" / "examples" / "stress-input.json").read_text(encoding="utf-8")
    )
    stress = ExperimentalStress()
    poor = await stress.analyze(stress_input)
    assert poor.status == "insufficient_data" and poor.score is None
    stress_input.acoustics = None  # The supplied WAV is shorter than the 30-second acoustic window.
    stress_input.workload.shift_elapsed_seconds = 3600
    fallback = await stress.analyze(stress_input)
    assert fallback.status == "ready" and any(factor.code == "workload_only" for factor in fallback.factors)
    print(json.dumps({"fixtures": findings, "replay": {"segments": len(playback), "facts": len(triage_result.facts),
                      "analysis_ms": replay_analysis_ms, "priority": triage_result.suggestion.priority},
                      "stress": {"poor_audio": poor.status, "workload_only_zone": fallback.zone}}, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--e5-dir", type=Path, required=True)
    parser.add_argument("--asr-model", type=Path, required=True)
    parser.add_argument("--ollama-url", default="http://127.0.0.1:11434")
    asyncio.run(check(parser.parse_args()))
