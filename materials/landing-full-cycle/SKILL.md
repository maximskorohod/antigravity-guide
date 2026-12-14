---
name: landing-full-cycle
description: >-
  Full-cycle workflow for building a standalone, high-converting HTML/CSS/JS landing page:
  interactive brief and planning, conversion and WCAG AA audit, parallel image generation,
  file://-compatible implementation, automated verification, local HTTP preview, and
  optional session token/task analytics dashboard. Use when asked to design, audit, build,
  verify, and launch a standalone landing page end-to-end.
---

# Landing Full-Cycle Workflow

Пошаговый процесс создания автономного лендинга (HTML5 + CSS3 + Vanilla JS без сборщика) от брифа до запуска и аналитики.

## 1. Планирование и бриф

1. Уточни у пользователя ключевые параметры (если не заданы):
   - целевая аудитория, УТП и оффер первого касания;
   - визуальная система (палитра, типографика, стиль фото);
   - состав секций и обязательные поля форм;
   - ограничения по хостингу и открытию (поддержка `file://` и локального HTTP-сервера).
2. Зафиксируй структуру и решения в `implementation_plan.md`.

## 2. Конверсионный и технический аудит плана

Перед написанием кода проверь план по чек-листу:

- **Конверсия**:
  - максимум 3 обязательных поля в форме записи (Имя, Телефон, Согласие);
  - предзаполнение услуги/специалиста из карточек и подсказка совместимости;
  - отложенная загрузка карты (локальный SVG-фасад вместо eager `<iframe>`);
  - мобильная липкая панель CTA (скрыта в Hero и в зоне финальной формы/футера).
- **Доступность (WCAG 2.1 AA) и современный веб**:
  - проверь контраст декоративных/акцентных цветов на всех фонах (для текста на светлом фоне используй затемнённый токен, например `#7A5E36`);
  - модальные окна на `<dialog closedby="any">`, FAQ на `<details name="faq">` с JS-fallback;
  - `scroll-margin-top` для якорных секций и поддержка `prefers-reduced-motion`.
- **Совместимость с `file://` и безопасность**:
  - обычные `<script defer src="...">` и единый глобальный объект данных вместо ES-модулей (чтобы избежать CORS на `file://`);
  - рендеринг только через DOM API и `textContent` (запрещён `innerHTML`).

## 3. Параллельная генерация ассетов

1. Запусти генерацию ключевых изображений параллельно через `image-generator` в единой стилистике.
2. Скопируй готовые `.jpg` в `assets/images/` и пропиши относительные пути в `js/data.js` и `index.html`.
3. Для портретов задай `object-position: 50% 20%`, чтобы лица не обрезались сверху.

## 4. Реализация

Раздели код на 4 файла:
- `index.html` — семантическая разметка, inline SVG-favicon, секции, `<dialog>`-окна.
- `css/styles.css` — дизайн-токены, адаптивные брейкпоинты (`>1024px`, `768–1024px`, `<768px`), `@starting-style` и обязательное правило `[hidden] { display: none !important; }` (чтобы `display: flex/grid` не перекрывал `hidden`).
- `js/data.js` — структурированные данные каталога, команды, отзывов и слотов времени.
- `js/app.js` — фильтрация, маска телефона с нормализацией вставки (`Ctrl+V`), локальное форматирование дат без `toISOString()`, безопасная обёртка над `localStorage` с fallback в памяти, сброс состояния формы при повторном открытии.

## 5. Проверка и запуск

1. Проверь синтаксис JS и прогони аудит структуры:
   ```powershell
   node --check <site-dir>\js\data.js
   node --check <site-dir>\js\app.js
   node "$env:USERPROFILE\.gemini\config\skills\landing-full-cycle\scripts\verify_site.js" <site-dir>
   ```
2. Для показа пользователю в браузере на Windows запусти HTTP-сервер **вне песочницы** (`BypassSandbox: true`, `IsDaemon: true`):
   ```powershell
   python -m http.server 8765 --directory <site-dir>
   ```
3. Зафиксируй итоги и проверенные файлы в `walkthrough.md`.

## 6. Аналитика токенов и задач (опционально)

Если пользователь просит отчёт по расходу токенов и выполненным задачам:
1. Извлеки реальные метрики из `transcript.jsonl` скриптом [extract_stats.js](./scripts/extract_stats.js):
   ```powershell
   node "$env:USERPROFILE\.gemini\config\skills\landing-full-cycle\scripts\extract_stats.js" <path-to-transcript.jsonl>
   ```
2. Построй интерактивный standalone-дашборд через скилл `generative_ui` (не встраивай выдуманные числа — используй только данные из лога).
