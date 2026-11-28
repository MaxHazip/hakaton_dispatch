# Backend — контракты v1.0.0

1. Обнови свою ветку из `main`. DTO уже находятся в `backend/app/schemas/models.py`.
2. Из корня проекта выполни `poetry env use python3.12` и `poetry install`. Настрой PostgreSQL и запусти FastAPI по [общей инструкции](../README.md).
3. Читай `rest-api.md`, `websocket.md`, `ai.md`, `enums.md` и `docs/backend.md`. Импортируй DTO из `backend.app.schemas.models`, порты из `backend.app.ai.ports`. ORM и бизнес-логика отдельно.
4. Реализуй REST по `schemas/openapi.json`, WS по `schemas/*Frame.json`; начни с Mock AI из `examples/`. Проверяй принадлежность, версии, состояния и ошибки.
5. Из корня проекта: `poetry run python -m pytest contracts/tests -q`. Генерация при согласованных изменениях: `poetry run python -m contracts.generate`, `poetry run python -m contracts.make_examples`, затем тесты.

Передай команде один commit контрактов. Не редактируй сгенерированные схемы и TS вручную. `generate.py` — не рабочий сервер. Первый результат: полный сценарий login → смена → вызов → WS → mock AI → ручное подтверждение → карточка. Полная спецификация: `docs/CONTRACT.md`.
