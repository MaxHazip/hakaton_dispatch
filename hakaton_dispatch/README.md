# Hakaton Dispatch

Монорепозиторий демонстрационной системы поддержки диспетчеров. Контракты уже встроены в проект; устанавливать отдельную библиотеку не требуется.

| Участник | Рабочая область | Инструкция |
|---|---|---|
| Backend | `backend/app/`, `migrations/` | [Backend](contracts/START_BACKEND.md) |
| AI | `backend/app/ai/` | [AI](contracts/START_AI.md) |
| Frontend | `frontend/` | [Frontend](contracts/START_FRONTEND.md) |

Обязательные DTO и правила: [контракты](contracts/README.md), [план команды](contracts/docs/TEAM.md).

Backend и AI запускают команды из корня проекта (Python 3.14+):

```bash
poetry install
poetry run python -m pytest contracts/tests -q
```

После мержа контрактов в `main` каждый участник обновляет свою ветку через merge `main`. Не создавайте отдельные несовместимые DTO. Frontend использует `frontend/src/types/contracts.ts`.

Учебный прототип на синтетических данных, не предназначенный для реальных медицинских вызовов.
