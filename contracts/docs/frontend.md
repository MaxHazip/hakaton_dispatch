# Инструкция участника — frontend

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
