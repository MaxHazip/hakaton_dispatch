# Общие перечисления — SMP v1.0.0

Справочник извлечён из исходного `backend/app/schemas/models.py`. Значения чувствительны к регистру; не переводить в JSON. `null` не является строкой. Подписи интерфейса переводить отдельно.

| Тип / поле | Допустимые значения |
|---|---|
| `Role` | `dispatcher`, `supervisor` |
| `Speaker` | `caller`, `dispatcher` |
| `Priority` | `green`, `yellow`, `red` |
| `Zone` | `green`, `yellow`, `red`, `unknown` |
| `CallStatus` | `active`, `completed`, `cancelled` |
| `SpeechStatus` | `open`, `draining`, `complete`, `failed` |
| `AnalysisStatus` | `pending`, `ready`, `insufficient_data`, `unavailable` |
| `Source` | `dual_channel`, `demo_replay`, `manual` |
| `LoginResponse.token_type` | `bearer` |
| `Fact.status` | `known`, `unknown`, `conflict` |
| `Fact.source` | `ai`, `dispatcher` |
| `FactEdit.status` | `known`, `unknown` |
| `Question.status` | `unanswered`, `answered`, `needs_review` |
| `AcousticFeatures.quality` | `good`, `low`, `unavailable` |
| `StressResult.status` | `ready`, `insufficient_data`, `unavailable` |
| `StressResult.quality` | `good`, `low`, `unavailable` |
| `Alert.status` | `new`, `acknowledged` |
| `Alert.kind` | `department_overload` |
| `AcousticUpdate.speaker` | `dispatcher` |
| `WSAuth.type` | `auth` |
| `WSAudio.type` | `audio.chunk` |
| `WSAudioEnd.type` | `audio.end` |
| `WSPing.type` | `ping` |
| `WSPong.type` | `pong` |
| `WSAuthed.type` | `auth.ok` |
| `WSError.type` | `error` |
| `WSCallReady.type` | `call.ready` |
| `WSAck.type` | `audio.ack` |
| `WSCallSnapshot.type` | `call.snapshot` |
| `WSStress.type` | `stress.updated` |
| `WSDashboard.type` | `dashboard.snapshot` |

Правила переходов и nullable-полей: `rest-api.md`, `websocket.md`, `ai.md` и полная спецификация `docs/CONTRACT.md`.
