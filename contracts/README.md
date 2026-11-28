# SMP Contracts — v1.0.0

Единая спецификация для трёх участников хакатона. Контракты встроены в проект, отдельный пакет не нужен. Это не готовый backend и не медицинский алгоритм. Все примеры синтетические. Прототип не предназначен для реальных вызовов.

## Содержимое

| Путь | Назначение |
|---|---|
| `docs/CONTRACT.md` | Нормативные правила поведения и интеграции |
| `docs/TEAM.md` | Инструкция каждому участнику, порядок работы и чек-лист |
| `../backend/app/schemas/models.py` | Единственный источник истины о структурах DTO |
| `../backend/app/ai/ports.py` | Python-интерфейсы AI-адаптеров |
| `../frontend/src/types/contracts.ts` | Сгенерированные типы для React + TS |
| `schemas/openapi.json` | OpenAPI 3.1 для REST, импорт в Swagger Editor/Postman |
| `schemas/*.json` | JSON Schema для WebSocket и AI DTO |
| `examples/*.json` | Тестовые ответы, входы AI, события и демонстрационный аудиочанк |
| `generate.py` | Генерация схем и TS из моделей |
| `make_examples.py` | Генерация и проверка примеров |
| `tests/test_contracts.py` | Проверки DTO и ряда инвариантов |

## Установка

Все файлы уже в репозитории. Из корня проекта (Python 3.12.x):

```bash
poetry env use python3.12
poetry install
poetry run python -m pytest contracts/tests -q
```

Тесты также проверяют, что OpenAPI, JSON Schema и TypeScript соответствуют текущим DTO. Отдельная проверка без перезаписи файлов: `poetry run python -m contracts.generate --check`.

При согласованных изменениях DTO, из корня проекта:

```bash
poetry run python -m contracts.generate
poetry run python -m contracts.make_examples
poetry run python -m pytest contracts/tests -q
tsc --strict --noEmit frontend/src/types/contracts.ts  # если установлен TypeScript
```

`generate.py` создаёт OpenAPI через декларативные заглушки FastAPI. Их нельзя использовать как production-роутеры: они не реализуют HTTP, авторизацию или бизнес-логику. Backend реализует API по схемам. Генератор сразу обновляет `frontend/src/types/contracts.ts`. Файлы JSON можно импортировать в тестовые моки.

Сначала прочитайте `docs/CONTRACT.md`, затем свою часть `docs/TEAM.md`. Не редактируйте сгенерированные файлы вручную. Версия REST и WS: `v1`.

## Быстрый старт по ролям

- Backend: `START_BACKEND.md`
- AI: `START_AI.md`
- Frontend: `START_FRONTEND.md`

Разделы `rest-api.md`, `websocket.md`, `ai.md` — извлечения из полной спецификации; `enums.md` — справочник из DTO. Нормативные форматы v1.0.0 не изменены.
