# Инструкция участника — backend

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
