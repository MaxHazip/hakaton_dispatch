"""Evaluate the I2 models on the synthetic corpus without publishing triage decisions."""

import argparse
import asyncio
import json
from pathlib import Path
from time import perf_counter
from urllib.request import Request, urlopen

from backend.app.schemas.models import Fact, Question, TriageInput, TriageOutput


HERE = Path(__file__).resolve().parent
FACT_TYPES = {
    "age": {"type": "integer"},
    "onset_minutes": {"type": "integer"},
    "chest_pain": {"type": "boolean"},
    "dizziness": {"type": "boolean"},
    "loss_of_consciousness": {"type": "boolean"},
    "shortness_of_breath": {"type": "boolean"},
    "blood_pressure": {"type": "object", "additionalProperties": False,
                       "properties": {"systolic": {"type": "integer"}, "diastolic": {"type": "integer"}},
                       "required": ["systolic", "diastolic"]},
}
PROMPT = (
    "Извлеки явно сообщённые факты из реплик заявителя учебного вызова. Каждая запись содержит code, "
    "value, номер реплики turn и короткую дословную цитату quote. Пропускай неизвестные и неупомянутые сведения. "
    "symptoms: dizziness (головокружение), chest_pain (боль в груди), shortness_of_breath (одышка или трудно дышать), "
    "loss_of_consciousness (потеря сознания). True при наличии симптома, false при явном отрицании этого же симптома. "
    "numbers: age (возраст в годах) и onset_minutes (сколько минут назад началось). Записывай числа цифрами. "
    "pressures: blood_pressure как пара systolic и diastolic, только если в цитате сообщены оба числа. "
    "На реплику «Можете мне помочь?» ответ: {\"symptoms\":[],\"numbers\":[],\"pressures\":[]}. "
    "Не назначай срочность."
)


def fact_group(codes):
    return {"type": "array", "items": {
        "type": "object", "required": ["code", "value", "turn", "quote"], "additionalProperties": False,
        "properties": {"code": {"type": "string", "enum": codes}, "value": FACT_TYPES[codes[0]],
                       "turn": {"type": "integer", "minimum": 1}, "quote": {"type": "string"}},
    }}


SCHEMA = {
    "type": "object", "required": ["symptoms", "numbers", "pressures"], "additionalProperties": False,
    "properties": {
        "symptoms": fact_group(["chest_pain", "dizziness", "loss_of_consciousness", "shortness_of_breath"]),
        "numbers": fact_group(["age", "onset_minutes"]),
        "pressures": fact_group(["blood_pressure"]),
    },
}


def read_fixtures():
    corpus, references, sample = [
        json.loads((HERE / filename).read_text(encoding="utf-8"))
        for filename in ("rag-corpus.v1.json", "triage-reference.v1.json", "script-example.v1.json")
    ]
    assert corpus["protocol_version"] == references["protocol_version"]
    assert corpus["review_status"] == references["review_status"] == "draft"
    scenarios = {row["id"]: row for row in corpus["scenarios"]}
    assert len(scenarios) == len(corpus["scenarios"])
    for case in references["cases"]:
        call = TriageInput.model_validate(case["input"])
        assert call.protocol_version == corpus["protocol_version"]
        speakers = {turn.id: turn.speaker for turn in call.transcript}
        assert len(speakers) == len(call.transcript) and case["publishable_priority_before_review"] is None
        for row in case["expected_facts"]:
            fact = Fact.model_validate(row)
            assert fact.code in FACT_TYPES
            assert all(speakers.get(key) == "caller" for key in fact.evidence_segment_ids)
        scenario = scenarios.get(case["scenario_id"])
        if case["scenario_id"] is not None:
            assert scenario is not None
        steps = scenario["steps"] if scenario else []
        assert [step["id"] for step in steps] == case["expected_question_ids"]
        for step in steps:
            Question(id=step["id"], fact_code=step["fact_code"], text=step["text"], status="unanswered")
    frontend = TriageOutput.model_validate(sample)
    demo = next(case for case in references["cases"] if case["split"] == "demo")
    assert str(frontend.call_id) == demo["input"]["call_id"] and frontend.suggestion.priority is None
    assert [question.id for question in frontend.questions] == demo["expected_question_ids"]
    return corpus["scenarios"], references["cases"]


def evaluate_search(model_dir, scenarios, cases):
    import numpy as np
    import onnxruntime as ort
    from tokenizers import Tokenizer

    options = ort.SessionOptions()
    options.intra_op_num_threads = 4
    session = ort.InferenceSession(str(model_dir / "model_qint8_avx512_vnni.onnx"), options,
                                   providers=["CPUExecutionProvider"])
    tokenizer = Tokenizer.from_file(str(model_dir / "tokenizer.json"))
    tokenizer.enable_truncation(max_length=512)

    def encode(text):
        part = tokenizer.encode(text)
        tensors = dict(input_ids=part.ids, attention_mask=part.attention_mask, token_type_ids=part.type_ids)
        hidden, = session.run(["last_hidden_state"], {
            item.name: np.array([tensors[item.name]], dtype=np.int64) for item in session.get_inputs()
        })
        mask = np.array(part.attention_mask)
        pooled = (hidden[0] * mask[:, None]).sum(axis=0) / mask.sum()
        vector = pooled / np.linalg.norm(pooled)
        assert vector.shape == (384,) and np.isfinite(vector).all()
        return vector

    passages = np.stack([encode("passage: " + scenario["retrieval_text"]) for scenario in scenarios])
    results = []
    for case in cases:
        text = " ".join(turn["text"] for turn in case["input"]["transcript"] if turn["speaker"] == "caller")
        start = perf_counter()
        scores = passages @ encode("query: " + text)
        results.append({
            "id": case["id"], "split": case["split"], "expected": case["scenario_id"],
            "rank": [{"id": scenarios[index]["id"], "cosine": round(float(scores[index]), 4)}
                     for index in scores.argsort()[::-1]],
            "elapsed_ms": round((perf_counter() - start) * 1000, 1),
        })
    return results


def evaluate_extraction(ollama_url, model, cases):
    results = []
    for case in cases:
        caller = [turn for turn in case["input"]["transcript"] if turn["speaker"] == "caller"]
        request = Request(ollama_url.rstrip("/") + "/api/chat", data=json.dumps({
            "model": model, "think": False, "stream": False, "keep_alive": "2m", "format": SCHEMA,
            "options": {"temperature": 0, "num_ctx": 2048, "num_predict": 512},
            "messages": [{"role": "system", "content": PROMPT}, {"role": "user", "content": "\n".join(
                f"{index}. {turn['text']}" for index, turn in enumerate(caller, start=1)
            )}],
        }, ensure_ascii=False).encode(), headers={"Content-Type": "application/json"})
        with urlopen(request, timeout=90) as response:
            data = json.load(response)
        expected = {fact["code"]: fact for fact in case["expected_facts"] if fact["status"] == "known"}
        observed = {}
        rejected = []
        for group in json.loads(data["message"]["content"]).values():
            for row in group:
                code, number, quote = row["code"], row["turn"], row["quote"].strip()
                if code in observed or not 1 <= number <= len(caller) or not quote or quote not in caller[number - 1]["text"]:
                    rejected.append(code)
                    continue
                observed[code] = (row["value"], caller[number - 1]["id"])
        correct = [code for code, (value, key) in observed.items()
                   if code in expected and type(value) is type(expected[code]["value"])
                   and value == expected[code]["value"] and key in expected[code]["evidence_segment_ids"]]
        results.append({
            "id": case["id"], "split": case["split"], "elapsed_ms": round(data["total_duration"] / 1e6, 1),
            "load_ms": round(data["load_duration"] / 1e6, 1), "expected": len(expected), "correct": len(correct),
            "missing_or_incorrect": sorted(set(expected) - set(correct)),
            "unexpected_or_incorrect": sorted(set(observed) - set(correct)), "rejected_quotes": rejected,
        })
    return results


async def evaluate(args):
    scenarios, cases = read_fixtures()
    report = {"fixtures": len(cases), "scenarios": len(scenarios)}
    if args.e5_dir:
        report["retrieval"] = evaluate_search(args.e5_dir, scenarios, cases)
    if args.ollama_url:
        report["llm"] = args.llm
        if args.asr_model:
            from backend.app.ai.benchmark_speech import replay
            from backend.app.ai.speech import FasterWhisperSpeech

            port = FasterWhisperSpeech(str(args.asr_model), device="cuda", compute_type="int8_float16")
            await port.warmup()
            playback, report["extraction"] = await asyncio.gather(
                replay(port), asyncio.to_thread(evaluate_extraction, args.ollama_url, args.llm, cases),
            )
            report["concurrent_asr_segments"] = len(playback)
        else:
            report["extraction"] = evaluate_extraction(args.ollama_url, args.llm, cases)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--e5-dir", type=Path)
    parser.add_argument("--ollama-url")
    parser.add_argument("--llm", default="qwen3:4b")
    parser.add_argument("--asr-model", type=Path)
    args = parser.parse_args()
    if args.asr_model and not args.ollama_url:
        parser.error("--asr-model requires --ollama-url")
    asyncio.run(evaluate(args))
