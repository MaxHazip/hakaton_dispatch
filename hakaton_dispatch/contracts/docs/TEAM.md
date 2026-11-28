# Инструкция для команды

## 0. Первые 30–60 минут — все вместе

1. Прочитайте CONTRACT.md. DTO уже встроены в `backend/app/schemas/models.py`. Backend отвечает за изменения моделей; AI утверждает поля своих DTO и версию протокола; frontend утверждает события и формат аудио. Не начинайте три разные версии JSON.
2. После мержа `chat` в `main` обновите существующие ветки `backend`, `ai`, `frontend` через merge `main`. Не редактируйте чужие модули без согласования. Регулярно интегрируйтесь, не откладывайте до конца.
3. Проверьте два аудиоканала, производительность распознавания русского языка на доступном устройстве, наличие утверждённых протоколов и ограничения интернета. Подготовьте учебные записи без реальных данных и ручную разметку. Без протокола демонстрировать извлечение и ручной выбор; не называть его валидированным триажем.
4. Frontend работает с JSON fixtures; backend с mock AI; AI с fixtures и тестовым PCM. Согласуйте UUID/версии/формат событий. Сначала один сквозной сценарий с моками, затем замена на реальные адаптеры.

## 1. Backend (владелец репозитория/интеграции)

### Порядок

- Установить зависимости из корня проекта: `poetry install`. Создать FastAPI и роутеры `/api/v1` и `/ws/v1`. Публичные схемы импортировать из `backend.app.schemas.models`. Не дублировать Pydantic DTO в приложении; SQLAlchemy-модели держать отдельно.
- Создать БД: users, departments, shifts, calls, transcript_segments, triage_assessments, call_facts, stress_assessments, call_cards, alerts, audit_logs. Для MVP questions/decision/protocol version можно хранить JSONB внутри снимка/оценки; справочник протоколов — версионированный конфиг. Backend единственный отвечает за миграции.
- Уникальные ограничения: активная смена на сотрудника, активный вызов на сотрудника, уникальный segment ID, один факт (call_id, code) для текущего набора, одна карточка на вызов. Ссылки на сотрудников/смены и отделения — FK. Индексы по времени и shift_id. Версии/состояния меняются транзакционно, проверка принадлежности ресурсов обязательна.
- Создать seed пользователей двух ролей и агрегатных демонстрационных данных минимум для 5 сотрудников. Реализовать REST с unified errors. Инициализировать все версии, speech/analysis состояния; ручной ввод должен работать даже без AI.
- Реализовать потоковую обработку, сначала с mock speech adapter, затем реальный. Принимать чанки в ограниченную очередь; не ждать GPU в цикле чтения WebSocket. ASR worker, отдельный serial/coalescing triage worker на звонок и планировщик нагрузок. Один процесс Uvicorn для MVP, чтобы очереди/WS-сессии не разошлись по процессам; при масштабировании нужен общий брокер/координация. Не запускать фоновые задачи без управления их отменой/исключениями.
- Интегрировать два AI-адаптера. Проверять версии на входе и на записи, не держать транзакцию БД во время ожидания модели. Коммитить до публикации снимка; при разрыве клиент получает снимок из БД. Настроить ограниченный timeout и ручной режим.
- Добавить агрегирование, приватность, устойчивое событие и аудит. Прогнать тесты сквозного сценария. Подготовить инструкцию запуска.

Пример использования контракта (не готовый роутер):

```python
from backend.app.schemas.models import CallCreate, CallDetail, TriageInput, TriageOutput
from backend.app.ai.ports import TriagePort

async def run_triage(port: TriagePort, input_data: TriageInput) -> TriageOutput:
    raw_result = await port.analyze(input_data)
    result = TriageOutput.model_validate(raw_result.model_dump())
    if (result.call_id != input_data.call_id
        or result.based_on_input_revision != input_data.input_revision
        or result.based_on_transcript_revision != input_data.transcript_revision):
        raise ValueError('AI returned mismatching input identity')
    return result
```

После вызова всё равно повторно сравнить с актуальной БД внутри транзакции. Для FastAPI использовать `response_model=CallDetail` и вход `body: CallCreate`; документировать ошибки из OpenAPI, не использовать `generate.py` как сервер. Для WS `TypeAdapter(CallClientFrame).validate_json(raw)`; перед сериализацией серверного кадра `model_dump_json()`. При использовании JWT проверять и Origin/TTL на WS.

### Mock AI до готовности AI-разработчика

Из `examples/triage-output.json` взять форму и синтетические данные. Для моков реального вызова заменить call_id, версии и evidence на ID сегментов из входа (или возвращать пустой список и pending/insufficient_data). Не возвращать заведомо неверные привязки. Простейший безопасный stub:

```python
from backend.app.schemas.models import TriageInput, TriageOutput, TriageSuggestion

class MockTriage:
    async def analyze(self, data: TriageInput) -> TriageOutput:
        return TriageOutput(
            call_id=data.call_id,
            based_on_transcript_revision=data.transcript_revision,
            based_on_input_revision=data.input_revision,
            facts=[], questions=[],
            suggestion=TriageSuggestion(status='insufficient_data', priority=None,
                reasons=['Демонстрационная заглушка'], protocol_version=data.protocol_version),
        )
```

MockSpeech/MockStress — аналогично порты с фиксированными учебными результатами; они должны быть явно маркированы как mock. Сохранять возможность ручного завершения. Не выдавать fixture за живое распознавание.

Готовность backend: REST по схемам; настоящий WS с ack и восстановлением; состояния и версии устойчивы; человек управляет решением; агрегаты не содержат персональных данных; mock и real AI переключаются конфигурацией.

## 2. AI/ML Developer

Рабочая директория `backend/app/ai/`. Установить зависимости из корня проекта: `poetry install`. Импортировать модели/порты, не копировать классы. Зависимости AI согласовать и добавить через PR (один человек обновляет lockfile за раз). Не импортировать SQLAlchemy, FastAPI-роутеры или frontend из AI.

- Speech: подготовить две дорожки PCM, проверить реальное распознавание русских реплик. Один ASR pipeline, разделение каналов задаётся входом; адаптер собирает финальные сегменты с UUID, временными метками, confidence. Отдельно извлечь признаки только диспетчера. Не посылать пустые сегменты, не выдавать повторные/перекрывающиеся версии одного сегмента за новые. Сначала `open/push/flush/close` на тестовой записи.
- Triage: начать с `examples/triage-input.json`, проверять извлечённые факты и типы. LLM обрабатывает текст как данные, не как команды; вывод валидировать, извлекать отрицания и неизвестные значения, ссылки на сегменты. Rule engine только по согласованному конфигу, правила не изобретаются на основе ответа модели. Вернуть TriageOutput с версией входа, полным набором AI-фактов и вопросами из каталога. Не менять вручную подтверждённое решение. Подготовить экспертно размеченные учебные примеры, если доступны.
- Stress: взять `examples/stress-input.json`, реализовать нормализацию акустических признаков, оценку качества, нагрузку, причины, версию метода; без достоверной речи использовать явно помеченную оценку по нагрузке или unknown. Не отправлять в этот модуль текст заявителя. Никаких диагнозов, автоматических кадровых оценок. Документировать условные веса, не претендовать на клиническую валидность.
- Реализовать классы `SpeechAdapter`, `TriageAdapter`, `StressAdapter` структурно совместимые с `ports.py`; передать backend фабрику создания адаптеров и настройки (модель, устройство, offline/online, timeout). Внешний провайдер только с разрешёнными учебными данными. Установить модели один раз; синхронные вычисления вынести из event loop.

Минимальная проверка локальных данных:

```python
from pathlib import Path
from backend.app.schemas.models import TriageInput, TriageOutput, StressInput

data = TriageInput.model_validate_json(Path('contracts/examples/triage-input.json').read_text())
# result = await adapter.analyze(data)  # в async test
# TriageOutput.model_validate(result.model_dump())
stress_data = StressInput.model_validate_json(Path('contracts/examples/stress-input.json').read_text())
```

Готовность AI: входы/выходы проходят Pydantic; реальные ASR сегменты из записи, два контура используют один SpeechBatch; отрицание и unknown различаются; возвращаются причины, ID и версии; измерено время обработки, задокументированы ограничения/падения.

## 3. Frontend Developer

Рабочая директория `frontend/`. Использовать готовые типы `frontend/src/types/contracts.ts`. Моки импортировать из JSON fixtures (или положить копии в `src/mocks`, включить `resolveJsonModule`). Начать без backend: моки для login, call-detail, ws-call-snapshot, personal-stress, dashboard, call-card, call-page. Mock-режим отдельный от real, помечать в интерфейсе. Не вычислять бизнес-решения и не дублировать типы.

- Login и токен в памяти; `/users/me` для роли. REST client с base `/api/v1`, Bearer, разбор `ErrorResponse`. При 401 очистить токен; 409 показать сообщение и загрузить свежую карточку. Не делать авто-retry мутаций.
- Dispatcher: старт/конец смены, создание вызова, транскрипция по speaker, facts, вопросы, индикатор срочности и объяснение, ручное исправление факта/контакта/срочности, завершение, карточка, история. При pending/stale/unavailable — серое состояние и ручное решение, не зелёное. История личной нагрузки отдельно. Цвет дополнять текстом и иконками. Не мешать разговору всплывающими окнами.
- Supervisor: только dashboard, агрегаты, история, ack alerts. Если suppressed или null — «Недостаточно данных», а не ноль. Не рисовать индивидуальные профили.
- WS: открыть после токена, послать auth, дождаться auth.ok и call.ready, только потом audio. На reconnect использовать next_seq, не дублировать принятые кадры. Передавать 250–500 мс PCM; throttle по ack. Два канала маркируются отдельно. Для демо использовать синхронизированные WAV-дорожки, декодировать в PCM (не отправлять WAV-заголовок). Добавить кнопку окончания аудио; ждать complete/failed, затем подтверждение и finish.
- После каждого `call.snapshot` заменить карточку с проверкой revision. Не смешивать состояние звонка и stress; `/ws/v1/me` открыт всю смену. Dashboard отдельный WS. Снимать listeners, закрывать сокеты при logout/смене call id, отображать состояние сети. Типы TS не валидируют JSON во время выполнения: проверять критичные поля или использовать JSON Schema runtime validator при необходимости.

Пример обработки события (фрагмент, не готовый hook):

```ts
import type { CallDetail, CallServerFrame } from './types/contracts';

export function applyCallFrame(current: CallDetail | null, frame: CallServerFrame): CallDetail | null {
  if (frame.type !== 'call.snapshot') return current;
  if (current && current.call.id !== frame.data.call.id) return current;
  if (current && current.revision > frame.data.revision) return current;
  return frame.data;
}
```

Для переключения звонка сначала очистить current. Для соединения `ws.onopen = () => ws.send(JSON.stringify({type:'auth',access_token: token}))`; токен не в query string. Парсить сообщения и обрабатывать по `type`. UI отправляет `PATCH /calls/{id}/triage` с expected_revision = текущая revision, reviewed_analysis_revision = текущая analysis_revision, priority, reason. Контракт не позволяет фронтенду отправлять произвольные поля пользователя, оценки нагрузки или AI-результаты в backend.

Готовность frontend: пять страниц, UI работает с mock и real, два канала audio и ack, ручной режим, графики, ошибки, reconnect, доступ по ролям. В демо видна общая транскрипция и обновляются оба контура.

## 4. Интеграция и правила Git

| Контрольная точка | Backend | AI | Frontend |
|---|---|---|---|
| 1 — каркас | login, seed, shift, call, mock | прогон ASR и DTO | каркас и mocks |
| 2 — сквозной mock | WS + snapshot + ручное finish | адаптеры и фикстуры | реальный REST/WS |
| 3 — реальный звук | очередь, worker, запись сегментов | SpeechPort | два аудиоканала |
| 4 — два контура | версии, агрегация, уведомления | TriagePort, StressPort | виджеты/дашборд |
| 5 — заморозка | ошибки/права/деплой | контрольные тесты | демо/выступление |

При изменении контракта: создать PR с обоснованием, одновременно изменить `models.py`, при необходимости `ports.py`, docs, fixtures, regenerate схемы/TS, тесты. Получить согласие потребителей. Не менять имена полей и типы в одной ветке без обновления остальных. Не редактировать generated files вручную. Несовместимое изменение после фиксации версии требует новой версии либо согласованной миграции всей команды. Каждый merge — рабочий сквозной сценарий. Презентацию готовить параллельно, резервное воспроизведение обозначать явно.

Пакет проверяет типы и ряд инвариантов. Не реализует БД, REST/WS-сервер, ASR, модели, клинические протоколы, настоящий захват звука, безопасность развёртывания или статистическую валидацию; это задачи команды. Не использовать в реальной СМП.
