# Frontend — контракты v1.0.0

1. Обнови свою ветку из `main`. Установи Node.js 22.12+ (рекомендуется 24 LTS), затем из `frontend/` запусти `npm ci` и `npm run dev`. Каркас React + TypeScript уже готов. Не удаляй сгенерированные типы. `npm run build` проверяет типы и собирает frontend.
2. Прочитай `rest-api.md`, `websocket.md`, `enums.md`, `docs/frontend.md`.
3. Используй готовый файл `frontend/src/types/contracts.ts`. Импортируй типы, не создавай свои несовместимые DTO. После согласованных изменений файл обновляет генератор автоматически.
4. `schemas/openapi.json` — маршруты/тела/коды REST (можно импортировать в Postman); `schemas/*Frame.json` и `AudioChunk.json` — форматы WS; `examples/` — моки. Для JSON-импортов настрой `resolveJsonModule` или загружай fixtures в тестах.
5. Сначала реализуй UI на моках, затем переключи на настоящий REST и WS. REST `/api/v1`, WS `/ws/v1`. Авторизация WS первым JSON-кадром, ожидание `auth.ok`/`call.ready`, аудио с ack и восстановлением seq. Не вычисляй триаж и стресс самостоятельно. Учитывай неизвестные/подавленные данные и устаревшие revision.

Основной режим — два отдельных микрофона в одном браузере (`dual_channel`), резерв — две локальные WAV-дорожки (`demo_replay`). Базовая реализация в `frontend/src/audio/live.ts`. Новые поля снимка `scenario_id`, `scenario_version`, `script_steps` могут быть null/null/[] до согласования сценариев; не вычисляй или не подставляй подсказки самостоятельно.

Проверка типов из корня проекта при установленном TypeScript: `tsc --strict --noEmit frontend/src/types/contracts.ts`. TS не валидирует JSON в runtime. Полная спецификация: `docs/CONTRACT.md`.
