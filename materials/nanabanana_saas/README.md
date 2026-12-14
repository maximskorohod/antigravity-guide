# NanoBanana Photo SaaS (MVP)

Минимальный рабочий MVP SaaS-сервиса для обработки фотографий с использованием API **Nano Banana 3** (`gemini-nano-banana-3`) на стеке **Python + FastAPI**.

> Подробный стратегический и архитектурный план развития сервиса до полноценного SaaS (мультитенантность, авторизация, биллинг, юнит-экономика, масштабирование и GTM) находится в файле [`PLAN.md`](PLAN.md).

---

## Архитектура и границы MVP

Сервис построен по модульной архитектуре без тяжёлой фронтенд-сборки (Node.js/npm не требуется):

- **Веб-интерфейс (`web.py`)**: минимальная одностраничная HTML5/CSS/JS-форма на `GET /` для загрузки фото, выбора пресета, превью «до/после», скачивания результата и просмотра истории задач.
- **API и жизненный цикл задач (`app.py`, `service.py`)**:
  - Поддержка асинхронного режима (`POST /api/v1/jobs` -> `202 Accepted` + опрос `GET /api/v1/jobs/{id}`) и синхронного режима (`?wait=true` -> `201 Created`).
  - Потоковая проверка размера загрузки (по умолчанию до 10 МБ) и верификация реального содержимого изображения через `Pillow`.
- **Хранение данных (`db.py`, `storage.py`)**:
  - Метаданные задач сохраняются в локальной SQLite БД (`WAL`-режим и потокобезопасная блокировка `RLock`).
  - Исходные и обработанные файлы сохраняются на диск с защитой от Path Traversal.
- **Адаптер Nano Banana 3 (`nanabanana_client.py`)**:
  - `live`: HTTP-интеграция через `httpx.AsyncClient` с `POST {NANABANANA_BASE_URL}/models/{NANABANANA_MODEL}:generateContent` (заголовок `x-goog-api-key`, `inlineData` в base64, экспоненциальные повторы при `429`/5xx/сетевых сбоях).
  - `demo`: локальная детерминированная обработка через `Pillow` (работает без внешнего API-ключа).
  - `auto` (по умолчанию): автоматически выбирает `live`, если задан `NANABANANA_API_KEY`, иначе `demo`.

### Доступные сценарии обработки (пресеты)
1. `enhance` — студийное улучшение света, контраста, резкости и цветопередачи.
2. `background_remove` — выделение объекта и удаление фона в прозрачный RGBA PNG.
3. `custom` — обработка по произвольному текстовому промпту пользователя (до 1000 символов).

### Что намеренно исключено из MVP
Согласно требованиям к минимальному MVP, в текущей версии отсутствуют:
- сложный многостраничный фронтенд;
- регистрация, JWT/API-ключи и разделение прав пользователей;
- биллинг, подписки и списание кредитов.

---

## Переменные окружения

Скопируйте `.env.example` в `.env` при необходимости переопределения параметров. Все переменные синхронизированы с `src/nanabanana_saas/config.py` и `.env.example`:

| Переменная | По умолчанию | Описание |
| :--- | :--- | :--- |
| `NANABANANA_PROVIDER` | `auto` | Режим адаптера: `auto`, `demo` или `live` |
| `NANABANANA_API_KEY` | `""` | API-ключ Gemini / Nano Banana 3 (обязателен для `live`) |
| `NANABANANA_BASE_URL` | `https://generativelanguage.googleapis.com/v1beta` | Базовый URL upstream API |
| `NANABANANA_MODEL` | `gemini-nano-banana-3` | Идентификатор модели Nano Banana 3 |
| `NANABANANA_TIMEOUT_SECONDS` | `30.0` | Таймаут HTTP-запроса к upstream API (сек) |
| `NANABANANA_MAX_RETRIES` | `2` | Максимум повторных попыток при временных сбоях |
| `DATABASE_PATH` | `data/nanabanana.db` | Путь к файлу базы данных SQLite |
| `STORAGE_DIR` | `data/storage` | Корневая папка для входных и выходных изображений |
| `MAX_UPLOAD_BYTES` | `10485760` | Максимальный размер загружаемого фото в байтах (10 МБ) |
| `APP_HOST` | `127.0.0.1` | Хост HTTP-сервера Uvicorn |
| `APP_PORT` | `8000` | Порт HTTP-сервера Uvicorn |

---

## Запуск и тестирование (Windows PowerShell)

Все команды выполняются из корневой папки проекта (`C:\Users\User\teamwork_projects\nanabanana_saas`).

### 1. Запуск в режиме Demo / Auto (без API-ключа)
```powershell
python -m uvicorn nanabanana_saas.app:app --app-dir src --host 127.0.0.1 --port 8000
```
После запуска откройте в браузере: `http://127.0.0.1:8000`

### 2. Запуск в режиме Live (с реальным ключом Nano Banana 3 / Gemini API)
```powershell
$env:NANABANANA_PROVIDER = "live"
$env:NANABANANA_API_KEY = "<your-api-key>"
$env:NANABANANA_MODEL = "gemini-nano-banana-3"
python -m uvicorn nanabanana_saas.app:app --app-dir src --host 127.0.0.1 --port 8000
```

### 3. Запуск автоматических тестов
```powershell
python -m pytest -v
```

*(Опционально, если пакеты ещё не установлены в окружение Python):*
```powershell
python -m pip install -e ".[dev]"
```

---

## Примеры вызовов API (Windows PowerShell)

### Проверка состояния сервиса и списка пресетов
```powershell
Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/v1/health" -Method Get
Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/v1/presets" -Method Get
```

### Синхронная обработка фото (`wait=true`) через `curl.exe`
```powershell
curl.exe -s -X POST "http://127.0.0.1:8000/api/v1/jobs?wait=true" `
  -F "file=@sample.jpg" `
  -F "preset=background_remove"
```

### Асинхронная отправка, проверка статуса и скачивание результата (`curl.exe` + `Invoke-RestMethod`)
```powershell
# 1. Отправка задачи (curl.exe работает во всех версиях Windows PowerShell)
$resp = curl.exe -s -X POST "http://127.0.0.1:8000/api/v1/jobs" `
  -F "file=@.\sample.jpg" `
  -F "preset=enhance" | ConvertFrom-Json
$jobId = $resp.job.id

# 2. Получение статуса задачи
Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/v1/jobs/$jobId" -Method Get

# 3. Скачивание обработанного изображения
Invoke-WebRequest -Uri "http://127.0.0.1:8000/api/v1/jobs/$jobId/result" -OutFile ".\result.png"
```
