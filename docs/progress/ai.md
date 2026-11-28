# Прогресс AI — Илья

Ветка `ai`. [Этапы И1–И4](../TEAM_TASKS.md)

| Этап | Результат и зависимость | Состояние |
| --- | --- | --- |
| И1 · Распознавание | Локальный `SpeechPort` выдаёт финальные реплики с ролями из двух каналов. Два прогона с учебных WAV на RTX 3060 дают сравнение с эталоном, задержку и расход ресурсов. | В работе |
| И2 · Учебные эталоны и модели | После И1 разметить вымышленные вызовы, отделить эталоны от корпуса поиска и согласовать факты, порядок шагов и учебную срочность. Передать Максиму ID и размерность эмбеддингов, Косте — пример скрипта. | Ожидает И1 |
| И3 · Анализ вызова и нагрузки | После И2 и согласования расширений интегрировать `TriagePort` и `StressPort`. Проверить привязку к репликам, отрицания, пустой поиск, отказ модели и плохую акустику. | Ожидает И2 и контракта |
| И4 · Приёмка | После И3 свести результаты распознавания, тестов сценариев и замеров. Проверить оба контура на одном интеграционном вызове вместе с командой. | Ожидает И3 и интеграции |

## И1 · 28.11.2026

- [Адаптер](../../backend/app/ai/speech.py) сохраняет роли из каналов, буферизует звук в памяти и отдаёт финальные реплики после паузы, по достижении предельной длины окна или при `flush`. Акустические признаки диспетчера отложены до И3.
- `python -m pytest contracts/tests backend/app/ai/tests -q` на Python 3.13.3 — 38 проверок прошли. В тестах `SpeechPort` тестовый декодер проверяет роли, временные метки, повторы аудио и отказ распознавания.
- Сквозная проверка [двух учебных WAV](../../demo/scenarios/first-call.md) с тестовым декодером сопоставила 8 из 8 окон с эталоном. По 4 окна на диспетчера и заявителя, лишних окон нет.
- Изолированный Python 3.12.15 установлен. RTX 3060 Laptop с 6144 МиБ видна через `nvidia-smi`. Реальное распознавание и измерения на GPU ожидают полной загрузки весов и зависимостей.
- Связанная карточка И1 в публичном списке GitHub Issues не найдена.
- Повторная диагностика на Python 3.12.15 — все 7 тестов адаптера прошли. CTranslate2 4.9.1 обнаруживает GPU и поддерживает `int8_float16`. Установка зависимостей завершилась. Из файлов модели кэш содержит конфигурацию, токенизатор и словарь. Замер ожидает полного `model.bin`.

### Повторить замер

Из корня проекта в отдельном окружении Python 3.12. Для GPU нужен рабочий CUDA runtime и доступные CTranslate2 библиотеки cuBLAS. По умолчанию CLI выбирает `cuda` и `int8_float16`. [Faster Whisper](https://github.com/SYSTRAN/faster-whisper) · [CTranslate2 4.6.3](https://github.com/OpenNMT/CTranslate2/releases/tag/v4.6.3)

```powershell
python -m pip install "pydantic>=2.7,<3" "faster-whisper==1.2.1" "ctranslate2>=4.6.3,<5" "psutil>=7,<8"
python -m backend.app.ai.benchmark_speech --model small --device cuda --runs 2
```

Для автономного запуска передай в `--model` каталог с загруженными весами. Кандидат для И1 — многоязычная модель `Systran/faster-whisper-small`, ревизия `536b0662742c02347bc0e980a01041f333bce120`. Скрипт пишет состояние загрузки и номер прогона в stderr, итоговый JSON идёт в stdout. Для проверки на CPU используй `--device cpu`, CLI выберет `int8`. [Веса модели](https://huggingface.co/Systran/faster-whisper-small/tree/536b0662742c02347bc0e980a01041f333bce120)

CLI подаёт обе дорожки в реальном темпе порциями по 500 мс. JSON содержит время до первой финальной реплики от начала вызова, задержку от конца эталонной реплики, долю словесных ошибок по ролям и потребление ресурсов. WER учитывает различия цифр и словесной записи числа. Видеопамять и загрузка GPU измеряются по всей видеокарте через `nvidia-smi`, память и CPU — по процессу Python.

### Продолжить прерванную загрузку на текущем ноутбуке

В соседнем каталоге `.ai-models` уже сохранены конфигурация, токенизатор, словарь и часть весов. `curl.exe` продолжит загрузку с имеющегося смещения и покажет прогресс. Запускай из `hakaton_dispatch-ai`.

```powershell
$modelDir = '..\.ai-models\faster-whisper-small'
$weights = Join-Path $modelDir 'model.bin'
if (-not (Test-Path -LiteralPath $weights)) {
    $partial = "$weights.part"
    curl.exe --fail --location --continue-at - --connect-timeout 15 --speed-limit 1024 --speed-time 45 --output $partial 'https://huggingface.co/Systran/faster-whisper-small/resolve/536b0662742c02347bc0e980a01041f333bce120/model.bin?download=true'
    if ($LASTEXITCODE -ne 0) { throw 'Загрузка весов прервалась. Частичный файл сохранён.' }
    if ((Get-FileHash -LiteralPath $partial -Algorithm SHA256).Hash -ine '3e305921506d8872816023e4c273e75d2419fb89b24da97b4fe7bce14170d671') {
        throw 'SHA-256 файла весов отличается от опубликованного.'
    }
    Rename-Item -LiteralPath $partial -NewName 'model.bin'
}
$cudaPath = Join-Path $env:LOCALAPPDATA 'Programs\Ollama\lib\ollama\cuda_v12'
if (Test-Path -LiteralPath (Join-Path $cudaPath 'cublas64_12.dll')) { $env:Path = "$cudaPath;$env:Path" }
& ..\.ai-python312\python.exe -m backend.app.ai.benchmark_speech --model $modelDir --device cuda --runs 2
```
