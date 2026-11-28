# Hakaton Dispatch

**Объединённый запуск трёх участников:** [инструкция Backend + AI + Frontend](docs/INTEGRATED_RUN.md).

Монорепозиторий демонстрационной системы поддержки диспетчеров. Контракты уже встроены в проект; устанавливать отдельную библиотеку не требуется.

| Участник | Рабочая область | Инструкция |
|---|---|---|
| Backend | `backend/app/`, `migrations/` | [Backend](contracts/START_BACKEND.md) |
| AI | `backend/app/ai/` | [AI](contracts/START_AI.md) |
| Frontend | `frontend/` | [Frontend](contracts/START_FRONTEND.md) |

Обязательные DTO и правила: [контракты](contracts/README.md), [план команды](contracts/docs/TEAM.md).

## Локальный запуск (этап 0.1)

Общее окружение: **Python 3.12.x**, Poetry 2.x, PostgreSQL 16, Node.js 22.12+ (рекомендуется 24 LTS), npm. Python 3.12 выбран для совместимости с будущими ASR/ML-библиотеками ([faster-whisper](https://github.com/SYSTRAN/faster-whisper), [PyTorch](https://pytorch.org/get-started/locally/), [Sentence Transformers](https://www.sbert.net/docs/installation.html)). AI-зависимости добавляются после выбора моделей и устройства, не входят в обязательную установку backend.

### 1. Backend и AI — из корня проекта

```bash
poetry env use python3.12
poetry install
poetry check --lock
poetry run python -m pytest contracts/tests backend/tests -q
```

На Windows укажите путь к Python 3.12 в `poetry env use`. Убедитесь, что `poetry run python --version` показывает 3.12.x.

### 2. PostgreSQL

Скопируйте `.env.example` в `.env` (на Linux: `cp .env.example .env`, только если файла ещё нет). Сгенерируйте собственный секрет командой `python -c "import secrets; print(secrets.token_hex(32))"` и установите его в `SECRET_KEY`. Пример содержит только учебные локальные параметры. При совместном/внешнем запуске замените пароль PostgreSQL, согласуйте `DATABASE_URL` с параметрами PostgreSQL; `.env` не коммитится.

Если Docker доступен, из корня:

```bash
docker compose up -d postgres
docker compose ps
```

Если Docker недоступен, запустите локальный PostgreSQL 16+ с установленным расширением pgvector. Через `psql` под администратором создайте роль `dispatch` и БД `ems_dispatch` с владельцем `dispatch` (пароль должен совпадать с `.env`). Например, в `psql`:

```sql
CREATE ROLE dispatch LOGIN;
\password dispatch
CREATE DATABASE ems_dispatch OWNER dispatch;
```

Проверьте подключение через `psql -h 127.0.0.1 -U dispatch -d ems_dispatch`. Используйте существующую БД вместо создания повторно, если она уже есть. Docker привязывает порт только к localhost; не включайте внешний доступ для учебной БД.

### 3. FastAPI

```bash
poetry run alembic upgrade head
poetry run python -m backend.app.seed_demo --demo
poetry run uvicorn backend.app.main:app --reload
```

Seed предназначен только для синтетической локальной базы. Он создаёт `dispatcher1` … `dispatcher5` и `supervisor` в одном отделении. Пароли генерируются отдельно и показываются один раз после успешного коммита; сохраните их безопасно. Повторный запуск не меняет пароли существующих пользователей и не сбрасывает статус активности.

Авторизация: `POST /api/v1/auth/login` с JSON `{"login":"dispatcher1","password":"<пароль из seed>"}`; ответ содержит `access_token`, `token_type`, `expires_in`, `user`. `GET /api/v1/users/me` принимает `Authorization: Bearer <access_token>`. По истечении 60 минут нужно войти повторно. JWT содержит ID пользователя, роль и отделение читаются из БД. Регистрации и refresh token нет. Для будущих маршрутов используйте `CurrentUser` и `require_roles` из `backend.app.core.dependencies`. Перед публичным развёртыванием настройте HTTPS и ограничение частоты login-запросов.

### API смен и вызовов

Все маршруты ниже требуют Bearer JWT и роль `dispatcher`. Руководителю они недоступны.

| Метод | Путь | Результат |
|---|---|---|
| GET | `/api/v1/shifts/current` | Текущая смена или `null` |
| POST | `/api/v1/shifts/start` | Открытая смена (201), без тела |
| POST | `/api/v1/shifts/end` | Закрытая смена, тело `{"shift_id":"<UUID>"}` |
| POST | `/api/v1/calls` | Новый вызов (201), тело `{"source":"manual"}` или `dual_channel` / `demo_replay` |
| GET | `/api/v1/calls` | Свои вызовы с `limit`, `offset`, `status` |
| GET | `/api/v1/calls/{call_id}` | Снимок своего вызова |
| POST | `/api/v1/calls/{call_id}/cancel` | Отмена, тело `{"expected_revision":0,"reason":"Учебная отмена"}` |
| PATCH | `/api/v1/calls/{call_id}/contact` | Полная замена контакта, `ContactEdit` |
| PATCH | `/api/v1/calls/{call_id}/facts/{code}` | Ручной факт, `FactEdit` |
| PATCH | `/api/v1/calls/{call_id}/triage` | Запись явного ручного выбора, `TriageEdit` |
| POST | `/api/v1/calls/{call_id}/finish` | Завершение вызова и сохранение итогового снимка, `CallFinish` |
| GET | `/api/v1/calls/{call_id}/card` | Сохранённая итоговая карточка |

Начать проверку удобно через Swagger: вход → Authorize → открыть смену → создать ручной вызов → посмотреть вызов → отменить → закрыть смену. При активном вызове закрыть смену нельзя; чужие ID возвращают 404. Повторный start/create, просроченная ревизия и терминальный вызов возвращают 409; получите свежий снимок, не повторяйте мутацию вслепую.

Смена и вызов синхронизируют изменения через блокировку строки диспетчера `SELECT FOR UPDATE`, аудит сохраняется в той же транзакции. При разработке следующих операций используйте тот же `DispatchRepository.transaction` перед чтением/изменением состояния. Снимки читаются с `FOR SHARE`.

Режим `manual` создаётся с `speech_status=complete` и пустыми фактами, без автоматической категории. Для учебного сквозного теста после создания вызова заполните контакт и факты, сохраните ручной выбор, закройте вызов с `manual_override_reason`, получите сохранённую карточку. Для каждой мутации передавайте актуальную `expected_revision` из последнего ответа. Подтверждение требует актуальную `reviewed_analysis_revision`; любая последующая правка вызова требует повторного подтверждения перед finish.

Ручной каталог `backend/app/services/demo_facts.py` содержит только типы полей из примеров DTO, не правила медицинской сортировки. До согласования протокола и AI обычное автоматизированное завершение не включено: необходимы явный ручной выбор, причина ручного завершения и завершённый/отказавший аудиопоток. `missing_fact_codes` перечисляет незаполненные поля учебного каталога и контакта, а не медицинские критерии обязательности. `protocol_notes` всегда пусты. Итоговая карточка неизменяема и записывается атомарно с завершением и аудитом. Это прототип на синтетических данных, не система реальных вызовов СМП.

Основной режим MVP — два отдельных микрофона в одном браузере (`dual_channel`); для проверки ASR доступен один микрофон. WebSocket `/ws/v1/calls/{call_id}`, worker `SpeechPort`, локальное распознавание и сохранение финальных сегментов подключены. См. [инструкцию живой демонстрации](demo/audio/LIVE.md) и [инструкцию потока](demo/audio/STREAM.md). `manual` остаётся ручным режимом. WAV используется только во внутренних тестах. MAX и реальная телефония отложены. Подготовка справочных материалов: [порядок передачи](docs/REFERENCE_INTAKE.md).

Проверьте [Swagger](http://127.0.0.1:8000/docs), [FastAPI](http://127.0.0.1:8000/health) и [PostgreSQL](http://127.0.0.1:8000/health/db). `/health` возвращает `status: ok` независимо от БД, `/health/db` выполняет `SELECT 1` и возвращает HTTP 503, если подключение недоступно. Начальная миграция создаёт 16 таблиц и включает расширение pgvector. См. [описание ORM](backend/app/models/README.md).

Дополнительная проверка реальной БД (после настройки `.env`):

```bash
RUN_DB_TESTS=1 poetry run python -m pytest backend/tests -q
```

### 4. Frontend — из `frontend/`

```bash
cd frontend
npm ci
npm run dev
```

Откройте http://127.0.0.1:5173. Интерфейс Кости использует настоящую серверную авторизацию, вызовы, историю и агрегаты; исходный мок-режим доступен отдельно (`VITE_DEMO_MOCK=1`). `npm run build` проверяет TS и собирает проект. Vite проксирует `/api/v1`, `/ws/v1`, `/health` на backend; по умолчанию `127.0.0.1:8000`.

### Работа в ветках

Прогресс Backend и инструкция по REST/WS нагрузки и агрегатам: [Б5](docs/progress/backend.md).

После мержа технической подготовки в `main` каждый участник обновляет свою ветку через merge `main`. Не создавайте отдельные несовместимые DTO. Frontend использует `frontend/src/types/contracts.ts`.

Учебный прототип на синтетических данных, не предназначенный для реальных медицинских вызовов.
