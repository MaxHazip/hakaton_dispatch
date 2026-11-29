"""Local model clients shared by triage and the synthetic evaluation."""

import json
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
    "Извлеки явно сообщённые факты из реплик заявителя учебного вызова. Каждая запись содержит code, "
    "value, номер реплики turn и короткую дословную цитату quote. Пропускай неизвестные и неупомянутые сведения. "
    "symptoms: dizziness (головокружение), chest_pain (боль в груди), shortness_of_breath (одышка или трудно дышать), "
    "loss_of_consciousness (потеря сознания). True при наличии симптома, false при явном отрицании этого же симптома. "
    "Дополнительные поля can_speak_full_sentences, regained_consciousness и head_impact — только явно названное поле "
    "с ответом да или нет либо с прямым утверждением или отрицанием, без выводов из других сведений. "
    "numbers: age (возраст в годах) и onset_minutes (сколько минут назад началось). Записывай числа цифрами. "
    "pressures: blood_pressure как пара systolic и diastolic, только если в цитате сообщены оба числа. "
    "На реплику «Можете мне помочь?» ответ: {\"symptoms\":[],\"numbers\":[],\"pressures\":[]}. "
    "Не повторяй одинаковые факты с одинаковыми значениями. "
    "Для каждого уникального сочетания code и value достаточно одной "
    "записи с наиболее подходящей исходной цитатой. "
    "Противоречащие значения сохраняй отдельными записями. "
    "Используй максимально короткие дословные цитаты. "
    "Не назначай срочность."
)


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
            "messages": [{"role": "system", "content": EXTRACTION_PROMPT}, {"role": "user", "content": "\n".join(
                f"{index}. {turn.text}" for index, turn in enumerate(turns, 1)
            )}],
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

            return Observations.model_validate_json(
                payload["message"]["content"],
                strict=True,
)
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
