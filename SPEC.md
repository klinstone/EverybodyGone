# SPEC.md — «Пустой мир» (MVP v2)

Многопользовательская веб-игра на выживание для компании 1–10 человек с ИИ-арбитром в формате «Общий экран (`/host`) + Смартфоны (`/play`)».

---

## 1. Концепция и инварианты сеттинга

1. **Сеттинг:** В один момент на всей Земле мгновенно исчезли абсолютно все люди, кроме участников партии. Животные, техника, здания и инфраструктура остались на месте.
2. **Абсолютное одиночество (жёсткий канон):** Других выживших людей в мире нет и появиться не может. В тексте запрещены любые намёки на живых людей (голоса в эфире, свежие костры, следы, «кто-то наблюдает»). Допустимые источники шума и дыма: автоматика, короткие замыкания, пожары от забытых приборов, животные, зацикленные записи.
3. **Канон по АЭС:** Современные реакторы глушатся автоматикой при потере персонала и сети; мгновенного «Чернобыля» в первые дни нет, риски локальны и растянуты во времени.
4. **Игроки отыгрывают самих себя:** Реальные имена/ники, возраст, пол (М/Ж — для корректного рода глаголов на русском), опциональная личная цель (`personal_goal`), 6 прикладных навыков (`0..3`) и до 6 предметов на руках. Черты характера (`traits`) убраны для простоты.
5. **Открытый мир:** Локации создаются динамически по мере перемещений игроков (город, дача, трасса, другой регион). На старте `vehicles = []` (машины появляются только через действия игроков / Арбитра).
6. **Старт партии:** Хост задаёт конкретную дату и время старта `start_datetime` (ISO `YYYY-MM-DDTHH:MM`, по умолчанию текущие дата/время), регион, лимит ходов и PvP (вкл/выкл). Сезон вычисляется автоматически по месяцу. Режим сложности единый (сбалансированный, без модификатора сложности). Игра стартует на отметке `elapsed_hours = 4` (прошло 4 часа с исчезновения). Над Ходом 1 отображается короткий авто-пролог. У всех игроков на старте `stress = 35`.
7. **Смерть окончательна:** Механика собак и «Чутья» полностью удалена. Погибший игрок остаётся в статусе `status = "dead"`. Если погибли все игроки — партия сразу переходит в `EPILOGUE`.

---

## 2. Стек и окружение

* **Бэкенд:** Python 3.12+, **FastAPI**, **Pydantic v2**, **SQLite** (`aiosqlite`, `WAL` mode), `httpx.AsyncClient`.
* **Фронтенд:** **React + TypeScript + Vite + Tailwind CSS**. В продакшене/Docker собирается в статику и раздаётся самим FastAPI на одном порту.
* **Реалтайм:** WebSockets + REST `GET /api/rooms/{code}/state` для восстановления после сна телефона.
* **Запуск:** 1 контейнер в `docker-compose.yml` + volume `./data:/app/data`. Строго `uvicorn --workers 1`.
* **Переменные окружения (`.env`):**
  * `OPENROUTER_API_KEY` (обязательно)
  * `OPENROUTER_MODEL` (по умолчанию `deepseek/deepseek-v4.1-flash-1214`)
  * `OPENROUTER_FALLBACK_MODEL` (по умолчанию `deepseek/deepseek-v4.1-flash-1214`)
  * `OPENROUTER_EPILOGUE_MODEL` (по умолчанию совпадает с `OPENROUTER_FALLBACK_MODEL`)
  * `OPENROUTER_REASONING_EFFORT` (по умолчанию `low`, НИКОГДА не `medium`)
  * `OPENROUTER_PROVIDERS` (опционально, CSV список провайдеров)
  * `PUBLIC_BASE_URL` (по умолчанию пусто → клиент использует `window.location.origin`)

---

## 3. Маршруты (4 страницы)

### 3.1. `/host` — Общий экран (ТВ / монитор)
* **`LOBBY`:** QR-код, код комнаты, настройки партии, карточки всех подключённых игроков (навыки и стартовые вещи видны всем).
* **`PLANNING`:**
  * На Ходе 1 сверху отображается блок авто-пролога.
  * Конкретная дата (`display_date`, например «15 декабря 2026, 20:00»), время суток, сезон, погода, регион, масштаб текущего хода.
  * Активные отряды и статусы готовности игроков. Для игроков с `is_ready == True` виден их `action_text` (никогда не показываются `secret_intent` и неготовые черновики).
  * Локации и машины: ресурсы локаций выводятся округлёнными уровнями (`empty` / `critical` / `low` / `enough` / `abundant`).
  * Статус 6 веток инфраструктуры, активные угрозы и краткая хроника.
  * При готовности всех активных не-AFK игроков запускается 5-секундный отсчёт (`countdown_started` / `countdown_cancelled`).
* **`RESOLVING`:** Показываются выпавшие публичные `d100` (только `{label, kind, participant_ids, effective_roll, roll_band, is_crit}` — **без `natural_roll` и модификаторов**, чтобы не выдавать штрафы `-3`/`-10` за секреты).
* **`REVIEW`:** Заголовок (`headline`), публичная сводка (`public_summary`, 100–140 слов), зацепка (`next_turn_hook`).
* **Панель хоста:** выбор шага (`4ч` / `12ч` / `1 день` / `3 дня` / `1 неделя` / `1 месяц`), `next_turn`, `force_resolve` (без 5с отсчёта), `retry_resolve` (повтор LLM с теми же сохранёнными `pending_rolls`), `toggle_afk`, `rollback_turn`, `trigger_epilogue`.
* **`EPILOGUE`:** Судьба группы → карточки всех живых и погибших игроков + кнопка **«Показать все тайны»** (`GET /api/rooms/{code}/epilogue/secrets`).

### 3.2. `/play` — Мобильный экран игрока
* `room_code`, `player_token` и текущий черновик ввода хранятся в `localStorage`.
* **`LOBBY`:** Анкета (имя, возраст, пол М/Ж, опциональная личная цель, 6 навыков `0..3`, стартовые вещи до 6 шт).
* **`PLANNING`:**
  * Блок отрядов: «Соло» по умолчанию, «Создать отряд» (`goal_text` до 200 симв.), редактировать цель / исключить участника / распустить (для создателя), присоединиться / выйти.
  * Действие: до 300 симв. в отряде (если пусто — Арбитру подставляется «Помогаю отряду с общей целью»), до 400 симв. соло (обязательно при готовности). Кнопки ролей (`role_tag`) убраны.
  * Сворачиваемое поле **«Секретное действие»** (`secret_intent`, до 300 симв.: `−3` к общему броску отряда или `−10` к соло-броску).
  * «Подтвердить ход» / «Отменить готовность».
* **`RESOLVING`:** Свой полный основной бросок (с `natural_roll` и модификаторами) + свой отдельный секретный бросок `d100` (только на этом телефоне).
* **`REVIEW`:** Личная заметка (`my_private_note`), точная дельта изменений (`my_turn_delta`: HP, стресс, добавленные/потраченные/сброшенные/не влезшие в 6/6 предметы `items_overflowed`, травмы, прокачка, переезд), карточка персонажа.

### 3.3. `/info` — Справка
* Статическая страница на русском: мир и канон, отряды и секреты, шкала `d100`, прокачка навыков на длинных ходах, 6 систем инфраструктуры.

### 3.4. `/admin123` — Панель отладки и соло-тестирования
* Полный сырой `GameState` JSON (включая точные числа ресурсов, `secret_log`, `canon_facts`, `pending_rolls`), лог `turns` (`llm_trace_json`, `rolls_json`, `reasoning_tokens`), инструменты соло-теста (`add_bot`, `autofill_bots`), быстрые ссылки на `/play`.

---

## 4. Модель данных (Pydantic v2)

Все модели наследуют `ConfigDict(extra="forbid")`. В LLM-схемах запрещены словари с динамическими ключами (`dict`).

* `Player`: `id`, `token`, `is_bot`, `name`, `age`, `gender`, `status` (`active|incapacitated|dead`), `is_afk`, `location_id`, `hp` (`0..100`), `stress` (`0..100`), `injuries`, `skills` (`0..3`), `personal_goal`, `carried` (лимит 6).
* `PlayerSubmission`: `player_id`, `squad_id`, `action_text`, `secret_intent`, `is_ready`.
* `PlayerTurnDelta`: `hp_delta`, `hp_after`, `stress_delta`, `stress_after`, `items_added`, `items_removed`, `items_dropped`, `items_overflowed`, `injuries_added`, `injuries_healed`, `skills_upgraded`, `moved_to_name`.
* `RollModifiers`: `help`, `state`, `secret`.
* `GameState`: `start_datetime`, `current_datetime`, `elapsed_hours`, `current_step_hours`, `display_date`, `time_of_day`, `season`, `region`, `weather`, `temperature_c`, `freezing_without_heat_hours`, `infrastructure`, `knowledge_archives`, `locations`, `vehicles` (пустой `[]` на старте), `players`, `active_threats`, `squads`, `submissions`, `pending_rolls`, `last_public_rolls`, `last_secret_rolls`, `last_narrative`, `previous_summary`, `last_player_notes`, `last_player_deltas`, `canon_facts` (FIFO, до 35), `chronicle_recent` (до 5), `chronicle_archive`, `secret_log`, `last_event_id`, `last_complication_ids`.

---

## 5. Игровая математика и детерминированный движок

### 5.1. Формула `d100`
* **Кому кидается:**
  * 1 общий `d100` на каждый активный **отряд** (состояние лидера + помощь + штрафы за секреты).
  * 1 `d100` на каждого активного не-AFK **соло-игрока**.
  * 1 отдельный приватный `d100` на каждый непустой `secret_intent` у активного не-AFK игрока.
  * 1 скрытый `defense_roll` для каждого активного игрока при `pvp_enabled=True`.
  * **`is_afk == True`:** публичный и секретный броски НЕ генерируются; Арбитр получает явный статус бездействия.
* **Модификаторы:**
  * `M_help` (отряд): `+3` за каждого активного участника сверх создателя (без искусственного потолка `+10`).
  * `M_state`: `-15` при наличии `major`/`critical` травмы, `-10` при `stress >= 70`.
  * `M_secret` (отряд): `-3` за КАЖДОГО участника отряда (включая создателя), указавшего непустой `secret_intent`.
  * `M_secret` (соло): `-10` при непустом `secret_intent`.
  * `M_total = clamp(M_help + M_state + M_secret, -40, +40)`, `E = clamp(N + M_total, 1, 100)`.
* **Исход (`roll_band`):** криты **строго по натуральному броску `N`**:
  * `N <= 2` → `critical_fail`; `N >= 99` → `critical_success`.
  * Иначе по `E`: `1..25` → `fail`, `26..45` → `fail_with_silver_lining`, `46..70` → `success_with_cost`, `71..100` → `success`.
* **Прокачка навыков:** строго при `step_hours >= 168`, максимум `+1` за ход, потолок `3`.

### 5.2. 6 веток «Часов распада» и время
* `current_datetime` сдвигается через `timedelta(hours=step_hours)`.
* `season` вычисляется по месяцу (`12,1,2=winter`, `3,4,5=spring`, `6,7,8=summer`, `9,10,11=autumn`).
* `display_date` форматируется по-русски (`«15 декабря 2026, 20:00»`).
* Ветки: `grid_power` (`<8`/`<20`/`20+`), `internet_cell` (`<10`/`<26`/`26+`), `heating` (`<20`/`<32`/`32+`), `tap_water` (`<20`/`<44`/`44+`, `pipes_burst` при `heating=="offline"` и `T <= -5°C` более 48ч), `food_status` (на морозе `<= 0°C` медленнее, монотонно), топливо (`fuel_gasoline`, `fuel_diesel` → `gelled` при **`T <= -30°C`**, `fuel_lpg`).
* `city_hazards`: `wrecked_traffic` (час старта `7..22`), `local_fires` (12ч–7д), `pests` (5д+, `T > 5°C`), `feral_dogs` (30д+), `structural_decay` (365д+).
* В `immediate_world_events` попадают только переходы `grid_power -> offline`, `heating -> offline`, `tap_water -> offline/pipes_burst`.

### 5.3. Расход ресурсов, события и осложнения
* До Арбитра списывается `ceil(step_hours / 24)` рационов еды и воды за каждого активного игрока (включая AFK; вода бесплатна при `well`, `river`, `rain_filter`), уменьшаются таймеры травм.
* Случайные события: 35% шанс, 9 директив (по 3 на тон, единые сбалансированные веса `0.25 / 0.40 / 0.35`), без повтора `last_event_id`.
* Осложнения: пул из 12 общих типов. Если среди бросков есть провалы или успехи с ценой, в `turn_context.complication_hints` передаются 2 случайных неповторяющихся типа (не совпадающих с предыдущим ходом).

---

## 6. Двухшаговый LLM-пайплайн (OpenRouter)

### 6.1. `llm_client.py`
* `httpx.Timeout(connect=20.0, read=120.0, write=30.0, pool=10.0)`.
* `reasoning: {"effort": "low"}` (никогда `"medium"`), `max_tokens: 16384`, `top_p: 0.95`.
* `strict: true` `json_schema` + `provider: {"require_parameters": true}`, автоматический откат на `json_object` при HTTP 400.
* Логируются `type(exc).__name__: exc` и `reasoning_tokens` (`usage.completion_tokens_details.reasoning_tokens`).
* Пауза `2.0` сек перед ретраем/fallback-моделью.

### 6.2. Арбитр (`ArbiterOutput`) и сжатие контекста
* Пустые неактивные локации (`is_base == False` и нет живых игроков) сжимаются до `{id, name, type, distance_note}`.
* `chronicle_archive` и `secret_log` ограничиваются последними 15 записями.
* `PlayerOp` включает `drop_carried: list[str] = []` (атомарный перенос в `stash`).
* `LocationOp` включает `clear_features: bool = False` (очистка `features` перед `add_features`). `add_stash` использует регистронезависимую дедупликацию.
* `canon_facts`: лимит `35` с **FIFO-ротацией** (удаляются самые старые записи).
* Дубли префикса `[Ход N]` вырезаются regex-ом `^(?:\[Ход\s+\d+\]\s*)+` перед добавлением.
* Строится `PlayerTurnDelta` на каждого игрока (включая `items_overflowed`).

### 6.3. Рассказчик (`NarratorOutput`)
Получает `public_facts`, `immediate_world_events`, `next_turn_hook_idea`, список игроков (`gender`, `is_afk`), `turn_context` и `previous_summary` (без `chronicle_public_entry`, секретов и фоновых диффов). Возвращает `{headline, public_summary, next_turn_hook}`.

### 6.4. Эпилог (`EpilogueOutput`)
Возвращает `{title, group_fate, player_fates: [{player_id, name, fate}], secrets_revealed}`.

---

## 7. SQLite, API и WebSocket

* **БД (`backend/db.py`, `WAL`):** таблицы `rooms (code PK, state_json, epilogue_json, updated_at)` и `turns (id PK, room_code, turn_number, state_before_json, actions_json, rolls_json, llm_trace_json, narrative_json, state_after_json, status, created_at)`. `pending_rolls` сохраняются в `turns.rolls_json` и `GameState.pending_rolls` ДО вызова OpenRouter.
* **REST:**
  * `POST /api/rooms` (`start_datetime`, `region`, `max_turns`, `pvp_enabled`)
  * `GET /api/rooms/{code}/state?role=host|player|admin&token=...`
  * `POST /api/rooms/{code}/join`, `PUT /api/rooms/{code}/profile`
  * `POST /api/rooms/{code}/squads`, `PUT /api/rooms/{code}/squads/{sid}`, `POST /api/rooms/{code}/squads/{sid}/kick`, `POST /api/rooms/{code}/squads/join`, `DELETE /api/rooms/{code}/squads/{sid}`
  * `POST /api/rooms/{code}/submit` (при готовности всех активных не-AFK запускается 5-секундный отсчёт)
  * `POST /api/rooms/{code}/host/action` (`start_game`, `next_turn`, `force_resolve`, `retry_resolve`, `rollback_turn`, `toggle_afk`, `trigger_epilogue`, `set_step_hours`)
  * `GET /api/rooms/{code}/epilogue/secrets`
  * `GET /api/rooms/{code}/admin`, `POST /api/rooms/{code}/admin/dev` (`add_bot`, `autofill_bots`)
* **WS `/ws/{code}?role=host|player|admin&token=...`:** события `state_updated`, `countdown_started`, `countdown_cancelled`, `rolls_ready` (санитизированные для `host`, полные свои для `player`, все для `admin`), `error`.
