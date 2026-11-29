"""Local model clients shared by triage and the synthetic evaluation."""

import json
import re
from http.client import HTTPConnection, HTTPException
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, StrictBool, StrictInt

from backend.app.ai.ports import AIUnavailable
from backend.app.schemas.models import DTO, Pressure, TranscriptSegment


class Observation(DTO):
    turn: StrictInt = Field(ge=1)
    quote: str = Field(min_length=1, max_length=4000)


class SymptomObservation(Observation):
    code: Literal["chest_pain", "dizziness", "loss_of_consciousness", "shortness_of_breath",
                  "can_speak_full_sentences", "regained_consciousness", "head_impact"]
    value: StrictBool


class NumberObservation(Observation):
    code: Literal["age", "onset_minutes"]
    value: StrictInt = Field(ge=0)


class PressureObservation(Observation):
    code: Literal["blood_pressure"]
    value: Pressure


class Observations(DTO):
    symptoms: list[SymptomObservation]
    numbers: list[NumberObservation]
    pressures: list[PressureObservation]

    @property
    def items(self) -> list[SymptomObservation | NumberObservation | PressureObservation]:
        return [*self.symptoms, *self.numbers, *self.pressures]


EXTRACTION_PROMPT = (
    "Ты извлекаешь явно сообщённые факты из пронумерованных реплик заявителя. "
    "Верни JSON с тремя массивами symptoms, numbers, pressures. "
    "Заполни каждый массив, для которого в репликах есть сведения, даже если остальные массивы пусты. "
    "Каждая запись: code, value, turn (номер реплики с 1), quote (дословная часть этой реплики). "
    "numbers: age — возраст человека в годах, onset_minutes — явно указанное время начала в минутах. "
    "Числа, записанные словами, переводи в целые числа. "
    "symptoms: dizziness — головокружение, chest_pain — боль в груди, "
    "shortness_of_breath — одышка, loss_of_consciousness — потеря сознания, "
    "can_speak_full_sentences — может говорить целыми фразами, "
    "regained_consciousness — сознание восстановилось, head_impact — удар головой. "
    "Значение true или false только при явном утверждении или отрицании. "
    "pressures: blood_pressure — объект с целыми systolic и diastolic, если сообщены оба числа. "
    "Не выдумывай факты, не ставь диагноз, не назначай срочность. "
    "Не включай гипотезы, вопросы и неизвестные значения. "
    "Повторы одного факта с тем же значением объединяй, противоречия сохраняй отдельно. "
    "Пустой массив означает, что соответствующих сведений нет. "
    "Все три массива пусты только если не сообщён ни один подходящий факт. "
    "Примеры ниже — отдельные разговоры, не данные текущего запроса."
)


# Balanced examples: teach the small model both inclusion and abstention.
# Different ages and phrasing from the smoke test prevent copying its expected answer.
_EXTRACTION_EXAMPLES = (
    ("1. Мне сорок два года.", {
        "symptoms": [], "numbers": [
            {"code": "age", "value": 42, "turn": 1, "quote": "сорок два года"},
        ], "pressures": [],
    }),
    ("1. Здравствуйте.\n2. У него болит в груди.\n3. Одышки нет.\n4. Давление 120/80.", {
        "symptoms": [
            {"code": "chest_pain", "value": True, "turn": 2, "quote": "болит в груди"},
            {"code": "shortness_of_breath", "value": False, "turn": 3, "quote": "Одышки нет"},
        ], "numbers": [], "pressures": [
            {"code": "blood_pressure", "value": {"systolic": 120, "diastolic": 80}, "turn": 4, "quote": "120/80"},
        ],
    }),
    ("1. Можете мне помочь? Возраст не знаю.", {
        "symptoms": [], "numbers": [], "pressures": [],
    }),
)


def extraction_messages(turns: list[TranscriptSegment]) -> list[dict[str, str]]:
    messages = [{"role": "system", "content": EXTRACTION_PROMPT}]
    for text, answer in _EXTRACTION_EXAMPLES:
        messages.extend([
            {"role": "user", "content": text},
            {"role": "assistant", "content": json.dumps(answer, ensure_ascii=False)},
        ])
    messages.append({"role": "user", "content": "\n".join(
        f"{index}. {turn.text}" for index, turn in enumerate(turns, 1)
    )})
    return messages


def literal_quote(text: str, quote: str) -> str | None:
    """Restore a literal source substring when only the case differs."""
    quote = quote.strip()
    if not quote:
        return None
    if quote in text:
        return quote
    # No fuzzy matching, punctuation removal, number conversion or word changes.
    matches = [
        match.group() for match in re.finditer(re.escape(quote), text, flags=re.IGNORECASE)
        if match.group().casefold() == quote.casefold()
    ]
    return matches[0] if len(matches) == 1 else None


class LocalOllama:
    def __init__(self, base_url: str, model: str = "qwen2.5:3b-instruct", timeout_seconds: float = 5):
        parts = urlsplit(base_url)
        if (parts.scheme != "http" or parts.hostname not in {"localhost", "127.0.0.1", "::1"}
                or parts.username or parts.password or parts.path not in {"", "/"} or parts.query or parts.fragment):
            raise ValueError("Ollama URL must be a local HTTP origin")
        if timeout_seconds <= 0:
            raise ValueError("Ollama timeout must be positive")
        self.host = parts.hostname
        self.port = parts.port or 80
        self.model = model
        self.timeout_seconds = timeout_seconds

    def extract(self, turns: list[TranscriptSegment]) -> Observations:
        body = json.dumps({
            "model": self.model, "think": False, "stream": False, "keep_alive": "5m",
            "format": Observations.model_json_schema(),
            "options": {"temperature": 0, "num_ctx": 4096, "num_predict": 1024},
            "messages": extraction_messages(turns),
        }, ensure_ascii=False).encode()
        connection = HTTPConnection(self.host, self.port, timeout=self.timeout_seconds)
        try:
            connection.request("POST", "/api/chat", body, headers={"Content-Type": "application/json"})
            with connection.getresponse() as response:
                if response.status != 200:
                    raise AIUnavailable("Local model request failed")
                payload = json.loads(response.read(128 * 1024))

            if payload.get("done_reason") == "length":
                raise AIUnavailable("Local fact model exceeded output token limit")

            observations = Observations.model_validate_json(
                payload["message"]["content"],
                strict=True,
            )
            for item in observations.items:
                if item.turn <= len(turns):
                    original = literal_quote(turns[item.turn - 1].text, item.quote)
                    if original is not None:
                        item.quote = original
            return observations
        except (OSError, HTTPException, ValueError, KeyError, TypeError):
            raise AIUnavailable("Local fact model did not return valid data") from None
        finally:
            connection.close()


class E5Encoder:
    """Load the pinned int8 ONNX snapshot once. Encode one text per request."""

    def __init__(self, model_dir: Path):
        import onnxruntime as ort
        from tokenizers import Tokenizer

        options = ort.SessionOptions()
        options.intra_op_num_threads = 4
        model_path = model_dir / "model_qint8_avx512_vnni.onnx"
        if not model_path.is_file():
            model_path = model_dir / "onnx" / model_path.name
        self._session = ort.InferenceSession(str(model_path), options,
                                             providers=["CPUExecutionProvider"])
        self._tokenizer = Tokenizer.from_file(str(model_dir / "tokenizer.json"))
        self._tokenizer.enable_truncation(max_length=512)

    def encode(self, text: str) -> list[float]:
        import numpy as np

        part = self._tokenizer.encode(text)
        tensors = dict(input_ids=part.ids, attention_mask=part.attention_mask, token_type_ids=part.type_ids)
        hidden, = self._session.run(["last_hidden_state"], {
            item.name: np.array([tensors[item.name]], dtype=np.int64) for item in self._session.get_inputs()
        })
        mask = np.array(part.attention_mask)
        pooled = (hidden[0] * mask[:, None]).sum(axis=0) / mask.sum()
        norm = np.linalg.norm(pooled)
        if pooled.shape != (384,) or not np.isfinite(norm) or norm == 0:
            raise AIUnavailable("Invalid local embedding")
        return (pooled / norm).tolist()
