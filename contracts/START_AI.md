# AI/ML — контракты v1.0.0

1. Обнови ветку из `main`. Из корня проекта выполни `poetry env use python3.12` и `poetry install`. Выбор и установку конкретных ML-зависимостей согласуйте с командой: базовая установка пока не включает тяжёлые модели или GPU-пакеты.
2. Прочитай `ai.md`, `enums.md`, `docs/ai.md`. Сигнатуры — `backend/app/ai/ports.py`, DTO — `backend/app/schemas/models.py`; импортируй их через `backend.app.ai.ports` и `backend.app.schemas.models`, не копируй.
3. Реализуй `SpeechAdapter` (open/push/flush/close), `TriageAdapter.analyze`, `StressAdapter.analyze` в `backend/app/ai/`. Передай Backend фабрику и зависимости. Без прямой записи в БД/WS.
4. Используй `examples/audio-chunk.json`, `speech-batch.json`, `triage-input.json`, `triage-output.json`, `stress-input.json`, `stress-result.json` и `schemas/`. Проверяй входы/выходы через `model_validate_json` / `model_validate`. Аудиочанк в примере демонстрирует формат, не заменяет запись речи.
5. Сначала протестируй независимые адаптеры на синтетических данных. Без утверждённого протокола — неизвестная срочность и ручной режим. Стресс — экспериментальный показатель нагрузки, не диагноз.

Пример из корня проекта: `poetry run python -c "from pathlib import Path; from backend.app.schemas.models import TriageInput; print(TriageInput.model_validate_json(Path('contracts/examples/triage-input.json').read_text()))"`.

Полная спецификация: `docs/CONTRACT.md`. Общие тесты: `poetry run python -m pytest contracts/tests -q`.
