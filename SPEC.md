# SPEC.md — «Пустой мир» (MVP v3)

Многопользовательская веб-игра на выживание для компании в формате «Общий экран (`/host`) + Смартфоны (`/play`)». Жёсткого верхнего лимита на число участников нет (технически поддерживается и 11–12+ игроков; размер промпта растёт пропорционально числу участников).

---

## 1. Концепция и инварианты сеттинга

1. **Сеттинг:** В один момент на всей Земле мгновенно исчезли абсолютно все люди, кроме участников партии. Животные, техника, здания и инфраструктура остались на месте.
2. **Абсолютное одиночество (жёсткий канон):** Других выживших людей в мире нет и появиться не может. В тексте запрещены любые намёки на живых людей (голоса в эфире, свежие костры, следы, «кто-то наблюдает»). Допустимые источники шума и дыма: автоматика, короткие замыкания, пожары от забытых приборов, животные, зацикленные записи.
3. **Игроки отыгрывают самих себя:** Реальные имена/ники, возраст, явный выбор пола (`М`/`Ж` без значения по умолчанию — для корректного рода глаголов на русском), 6 прикладных навыков (`0..3`) и до **8** предметов в сумке. Черты характера (`traits`) и личная цель (`personal_goal`) убраны для простоты.
4. **Открытый мир:** Локации создаются динамически по мере перемещений игроков (город, дача, трасса, другой регион). На старте `vehicles = []` (машины появляются только через действия игроков / Арбитра).
5. **Старт партии и цель по времени:** Хост задаёт конкретную дату и время старта `start_datetime` (ISO `YYYY-MM-DDTHH:MM`, по умолчанию текущие дата/время), регион, целевую длительность выживания (`target_years`, `target_months`, `target_days` → `target_hours`, минимум `24` ч) и PvP (вкл/выкл). Сезон вычисляется автоматически по месяцу. Режим сложности единый (сбалансированный, без модификатора сложности). Игра стартует на отметке `elapsed_hours = 4` (прошло 4 часа с исчезновения). Над Ходом 1 отображается короткий авто-пролог с сезоном в именительном падеже (`зима`/`весна`/`лето`/`осень`). У всех игроков на старте `stress = 35`.
6. **Смерть окончательна:** Механика собак и «Чутья» полностью удалена. Погибший игрок остаётся в статусе `status = "dead"`, все его травмы очищаются (`injuries = []`). Если погибли все игроки — партия сразу переходит в `EPILOGUE` (`epilogue_reason = "all_dead"`, `can_continue_sandbox = False`).
7. **Достижение цели и песочница:** Если `sandbox_mode == False` и `elapsed_hours >= target_hours` при наличии живых участников, после завершения хода партия переходит в `EPILOGUE` (`epilogue_reason = "goal_reached"`, `can_continue_sandbox = True`). Хост может продолжить партию в бесконечном режиме песочницы командой `continue_sandbox` (`sandbox_mode = True`, эпилог очищается, игра возвращается в `PLANNING`).
8. **Необратимость ходов и эпилога:** Возможность отката хода (`rollback_turn`) полностью удалена. Если эпилог уже сгенерирован (`phase == "EPILOGUE"` и `epilogue != null`), повторный запуск `trigger_epilogue` запрещён (кнопка скрыта на `/host`, бэкенд возвращает `409 Conflict`).
9. **Только 2 игровых маршрута:** Страницы `/info` и `/admin123`, а также соответствующие dev/admin API-эндпоинты полностью удалены из проекта.

---

## 2. Правила текстов UI

* В пользовательском интерфейсе `/host` и `/play` **запрещены** внутренние технические термины (`Арбитр`, `LLM`, `нейросеть`, `модель`, `Рассказчик`). В фазе расчёта хода на `/host` и `/play` отображается заголовок `ИИ думает...` и подпись `А кубик пока кидается...`.
* Везде вместо «ТВ» используется «общий экран», вместо «на руках» — «в сумке».
* Кнопка «Сменить» на `/host` полностью отсутствует во всех фазах.
* Подписи полей, подсказки и кнопки должны быть максимально лаконичными.
* При отображении кубиков: слово `nat` не используется. Если модификаторов не было (`modifier_total == 0`) — показывается только одно итоговое число. Если модификаторы были — мелким шрифтом под числом пишется `Изначально: N`. Бейдж крита — просто `КРИТ!`.

---

## 3. Стек и окружение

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

## 4. Маршруты (2 страницы)

### 4.1. `/host` — Общий экран
* **`LOBBY`:** QR-код, код комнаты, настройки партии (дата старта, регион, цель выживания в годах/месяцах/днях с пресетами «10 дней» / «3 месяца» / «1 год», PvP), карточки всех подключённых игроков (навыки и стартовые вещи в сумке до 8 шт видны всем).
* **Компактная компоновка без прокрутки страницы (`PLANNING` / `RESOLVING` / `REVIEW`):** на десктопе/общем экране интерфейс укладывается в высоту окна (`lg:h-screen`):
  * Сверху: компактная строка статуса (фаза, ход, шаг, прогресс «Прожито: X дн. из Y дн.» или бейдж «Песочница», дата, время суток, сезон, регион, погода, температура).
  * Слева: узкая колонка участников с готовностью, статусами/AFK и подтверждённым действием, ниже компактный блок активных отрядов и угроз.
  * По центру (максимальная ширина): фокус-панель (пролог на Ходе 1 / анимация кубиков / итоги хода), компактная панель 6 систем инфраструктуры и панель **Локации и транспорт** (всегда в зоне видимости, без прокрутки страницы вниз). В каждой карточке локации показаны бейджи находящихся там игроков (живые обычным цветом, погибшие приглушённо), округлённые ресурсы (`empty` / `critical` / `low` / `enough` / `abundant`), источники и привязанный транспорт.
  * Справа: выдвижная панель **Хроники** (по умолчанию **свёрнута** в узкую полосу, чтобы освободить место центру; при раскрытии — отдельная независимая прокрутка, новые ходы сверху, без подписи `(новые сверху)`).
* **Симуляция броска кубика (`RESOLVING` → `REVIEW` / `EPILOGUE`):**
  * Пока идёт расчёт хода, вместо реального числа быстро сменяются случайные числа `1..100`, затем за ~3–4 секунды скорость плавно замедляется и переходит на ровный медленный темп до получения ответа.
  * Когда расчёт готов, сначала на короткую паузу (~1.2 сек) фиксируется истинное значение кубиков (с итогом и `КРИТ!` при крите), и сразу после этого появляется текст итогов хода / эпилога.
  * На общем экране показываются только `{label, kind, participant_ids, effective_roll, roll_band, is_crit}` — **без `natural_roll` и модификаторов**, чтобы не выдавать штрафы `-3`/`-10` за секреты.
* **`REVIEW`:** Заголовок (`headline`), публичная сводка (`public_summary`, ориентировочно **7–10 предложений**), зацепка (`next_turn_hook`), условный цветной бейдж типа случайного события (`last_random_event_tone`) и условный компактный список «Изменения мира» (`last_infra_changes`).
* **Панель хоста:** выбор шага (`4ч` / `12ч` / `1 день` / `3 дня` / `1 неделя` / `1 месяц`) — **доступен только в фазе `PLANNING`**, в остальных фазах кнопки заблокированы; `next_turn`, `force_resolve` (без 5с отсчёта), `retry_resolve` (повтор расчёта с теми же сохранёнными `pending_rolls`), `toggle_afk`, `trigger_epilogue` (недоступна, если эпилог уже сгенерирован).
* **`EPILOGUE`:** Причина финала, судьба группы, карточки всех живых и погибших игроков, сводка последнего хода (`last_narrative`), кнопка **«Показать все тайны»** (`GET /api/rooms/{code}/epilogue/secrets`), кнопка **«Продолжить (Песочница)»** (только при `can_continue_sandbox == True`) и кнопка **«Новая игра»**.

### 4.2. `/play` — Мобильный экран игрока
* `room_code`, `player_token` и текущий черновик ввода хранятся в `localStorage`.
* Кнопка «Выйти» показывает диалог подтверждения («Вы уверены, что хотите выйти? Персонаж будет помечен как AFK.» во время игры / подтверждение выхода в `LOBBY`) и вызывает `POST /api/rooms/{code}/leave`.
* **`LOBBY`:** Анкета (имя, возраст, **явный выбор пола `М`/`Ж` без значения по умолчанию** и без лишних приписок, 6 навыков `0..3`, стартовые вещи в сумке до **8** шт). Без `traits` и без `personal_goal`.
* **`PLANNING`:**
  * Блок отрядов: «Соло» по умолчанию, «Создать отряд» (`goal_text` до 200 симв.), редактировать цель / исключить участника / распустить (для создателя), присоединиться / выйти.
  * Действие: до 300 симв. в отряде (если пусто — Арбитру подставляется «Помогаю отряду с общей целью»), до 400 симв. соло (обязательно при готовности).
  * Сворачиваемое поле **«Секретное действие»** (`secret_intent`, до 300 симв.: «Видно только вам.», `−3` к общему броску отряда или `−10` к броску основного хода в соло).
  * «Подтвердить ход» / «Отменить готовность».
* **`RESOLVING`:** Та же анимация вращения и замедления для личного основного и секретного кубика `d100`, затем фиксация истинного значения (без `nat:` — при наличии модификаторов мелким шрифтом `Изначально: N`, при отсутствии модификаторов только одно число) перед показом текста итогов.
* **`REVIEW`:** Блок **«Твоя заявка в этом ходу»**, личная заметка (`my_private_note`), точная дельта изменений (`my_turn_delta`: HP, стресс, добавленные/потраченные/выложенные/не влезшие в `8/8` предметы `items_overflowed`, травмы и `injuries_healed`, прокачка, переезд), индикатор типа случайного события (`last_random_event_tone`), список «Изменения мира» (`last_infra_changes`), карточка персонажа (`В сумке (X/8)`) и карточка **текущей локации игрока** (только его локация с именами всех, кто сейчас там находится, ресурсами, источниками и предметами на месте).

---

## 5. Модель данных (Pydantic v2)

Все модели наследуют `ConfigDict(extra="forbid")`. В LLM-схемах запрещены словари с динамическими ключами (`dict`).

* `Player`: `id`, `token`, `is_bot`, `name`, `age`, `gender`, `status` (`active|incapacitated|dead`), `is_afk`, `location_id`, `hp` (`0..100`), `stress` (`0..100`), `injuries`, `skills` (`0..3`), `carried` (лимит **8**).
* `PlayerSubmission`: `player_id`, `squad_id`, `action_text`, `secret_intent`, `is_ready`.
* `PlayerTurnDelta`: `hp_delta`, `hp_after`, `stress_delta`, `stress_after`, `items_added`, `items_removed`, `items_dropped`, `items_overflowed`, `injuries_added`, `injuries_healed`, `skills_upgraded`, `moved_to_name`.
* `InfraChange`: `field`, `label`, `before`, `after`.
* `RollModifiers`: `help`, `state`, `secret`.
* `GameState`: `target_years`, `target_months`, `target_days`, `target_hours`, `sandbox_mode`, `epilogue_reason` (`goal_reached|all_dead|manual|null`), `can_continue_sandbox`, `start_datetime`, `current_datetime`, `elapsed_hours`, `current_step_hours`, `display_date`, `time_of_day`, `season`, `region`, `weather`, `temperature_c`, `freezing_without_heat_hours`, `infrastructure`, `knowledge_archives`, `locations`, `vehicles` (пустой `[]` на старте), `players`, `active_threats`, `squads`, `submissions`, `pending_rolls`, `last_public_rolls`, `last_secret_rolls`, `last_narrative`, `previous_summary`, `last_player_notes`, `last_player_deltas`, `last_random_event_tone`, `last_infra_changes`, `canon_facts` (FIFO, до 35), `chronicle_recent` (до 5), `chronicle_archive`, `secret_log`, `last_event_id`, `last_complication_ids`, `log_filename`.

---

## 6. Игровая математика и детерминированный движок

### 6.1. Формула `d100` и летальные действия
* **Кому кидается:**
  * 1 общий `d100` на каждый активный **отряд** (состояние лидера + помощь + штрафы за секреты).
  * 1 `d100` на каждого активного не-AFK **соло-игрока** с непустым `action_text`.
  * 1 отдельный приватный `d100` на каждый непустой `secret_intent` у активного не-AFK действующего игрока.
  * 1 скрытый `defense_roll` генерируется **ТОЛЬКО** если `pvp_enabled == True` И в одной локации находится минимум **2** активных игрока (в соло или при полном разделении по локациям `defense_rolls = {}`).
  * **Бездействие (`is_afk == True` или пустая соло-заявка при `force_resolve`):** публичный и секретный броски НЕ генерируются; Арбитр получает явные флаги `is_afk` / `is_idle`.
* **Модификаторы:**
  * `M_help` (отряд): `+3` за каждого активного участника сверх создателя (без искусственного потолка `+10`).
  * `M_state`: `-15` при наличии `major`/`critical` травмы, `-10` при `stress >= 70`.
  * `M_secret` (отряд): `-3` за КАЖДОГО участника отряда (включая создателя), указавшего непустой `secret_intent`.
  * `M_secret` (соло): `-10` при непустом `secret_intent`.
  * `M_total = clamp(M_help + M_state + M_secret, -40, +40)`, `E = clamp(N + M_total, 1, 100)`.
* **Исход (`roll_band`):** криты **строго по натуральному броску `N`**:
  * `N <= 2` → `critical_fail`; `N >= 99` → `critical_success`.
  * Иначе по `E`: `1..25` → `fail`, `26..45` → `fail_with_silver_lining`, `46..70` → `success_with_cost`, `71..100` → `success`.
* **Правило летальных действий:** если игрок явно совершает заведомо смертельное действие, при `N <= 98` персонаж погибает (`status = "dead"`, `hp = 0`, травмы очищаются); выжить чудом можно только при `N >= 99`.
* **Прокачка навыков:** строго при `step_hours >= 168`, максимум `+1` за ход, потолок `3`.

### 6.2. 6 веток «Часов распада» и время
* `current_datetime` сдвигается через `timedelta(hours=step_hours)`.
* `season` вычисляется по месяцу (`12,1,2=winter`, `3,4,5=spring`, `6,7,8=summer`, `9,10,11=autumn`).
* `display_date` форматируется по-русски (`«15 декабря 2026, 20:00»`).
* Ветки: `grid_power` (`<8`/`<20`/`20+`), `internet_cell` (`<10`/`<26`/`26+`), `heating` (`<20`/`<32`/`32+`), `tap_water` (`<20`/`<44`/`44+`, `pipes_burst` при `heating=="offline"` и `T <= -5°C` более 48ч), `food_status` (на морозе `<= 0°C` медленнее, монотонно), топливо (`fuel_gasoline`, `fuel_diesel` → `gelled` при **`T <= -30°C`**, `fuel_lpg`).
* `city_hazards`: `wrecked_traffic` (час старта `7..22`), `local_fires` (12ч–7д), `pests` (5д+, `T > 5°C`), `feral_dogs` (30д+), `structural_decay` (365д+).
* В `immediate_world_events` попадают только переходы `grid_power -> offline`, `heating -> offline`, `tap_water -> offline/pipes_burst`.
* Все реальные переходы 8 полей `infrastructure` и новые теги `city_hazards` записываются в `last_infra_changes` (`{field, label, before, after}`) и показываются в `REVIEW`.

### 6.3. Расход ресурсов, события и осложнения
* До Арбитра списывается `ceil(step_hours / 24)` рационов еды и воды за каждого активного игрока (включая AFK; вода бесплатна при `well`, `river`, `rain_filter`), уменьшаются таймеры травм. Код формирует краткий список `pre_tick_consumed` и передаёт его Арбитру в `turn_context`, исключая двойное списание.
* Случайные события: 35% шанс, 9 директив (по 3 на тон, единые веса `0.25 / 0.40 / 0.35`), без повтора `last_event_id`. При срабатывании тон сохраняется в `last_random_event_tone` (иначе `None`).
* Осложнения: пул из 12 общих типов. Если среди бросков есть провалы или успехи с ценой, в `turn_context.complication_hints` передаются 2 случайных неповторяющихся типа (не совпадающих с предыдущим ходом).

---

## 7. Двухшаговый LLM-пайплайн (OpenRouter)

### 7.1. `llm_client.py`
* `httpx.Timeout(connect=20.0, read=120.0, write=30.0, pool=10.0)`.
* `reasoning: {"effort": "low"}` (никогда `"medium"`), `max_tokens: 16384`, `top_p: 0.95`.
* `strict: true` `json_schema` + `provider: {"require_parameters": true}`, автоматический откат на `json_object` при HTTP 400.
* Логируются `type(exc).__name__: exc` и `reasoning_tokens` (`usage.completion_tokens_details.reasoning_tokens`).
* Пауза `2.0` сек перед ретраем/fallback-моделью.

### 7.2. Арбитр (`ArbiterOutput`) и сжатие контекста
* `facts: list[FactItem] = Field(..., min_length=1)` — минимум один факт обязателен.
* Пустые неактивные локации (`is_base == False` и нет живых игроков) сжимаются до `{id, name, type, distance_note}`.
* `chronicle_archive` и `secret_log` ограничиваются последними 15 записями.
* В `turn_context` передаются `pre_tick_consumed`, `pre_tick_warnings`, `complication_hints`.
* В `untrusted_player_submissions.submissions` присутствуют все активные игроки с флагами `is_afk` и `is_idle`.
* `PlayerOp` включает `drop_carried` (атомарный перенос в `stash`), `heal_injuries` (нечёткое удаление травм с записью в `injuries_healed`), `reduce_injury_hours` (уменьшение `hours_remaining` всех текущих травм игрока, удаление упавших `<= 0` с записью в `injuries_healed`).
* При смерти игрока (`status == "dead"` или `hp <= 0`) его список `injuries` принудительно очищается.
* `LocationOp` включает `clear_features: bool = False`. `add_stash` использует регистронезависимую дедупликацию.
* `canon_facts`: лимит `35` с **FIFO-ротацией**.
* Дубли префикса `[Ход N]` вырезаются regex-ом `^(?:\[Ход\s+\d+\]\s*)+` перед добавлением.
* Строится `PlayerTurnDelta` на каждого игрока (включая `items_overflowed` при превышении **8/8** и `injuries_healed`).

### 7.3. Рассказчик (`NarratorOutput`)
Получает `public_facts`, `immediate_world_events`, `next_turn_hook_idea`, список игроков (`gender`, `is_afk`), `turn_context` и `previous_summary` (без `chronicle_public_entry`, секретов и фоновых диффов). Возвращает `{headline, public_summary, next_turn_hook}`, где `public_summary` — ориентировочно **7–10 предложений**.

### 7.4. Эпилог (`EpilogueOutput`)
Возвращает `{title, group_fate, player_fates: [{player_id, name, fate}], secrets_revealed}`.

---

## 8. SQLite, автологирование, API и WebSocket

* **БД (`backend/db.py`, `WAL`):** таблицы `rooms (code PK, state_json, epilogue_json, updated_at)` и `turns (id PK, room_code, turn_number, state_before_json, actions_json, rolls_json, llm_trace_json, narrative_json, state_after_json, status, created_at)`. `pending_rolls` сохраняются в `turns.rolls_json` и `GameState.pending_rolls` ДО вызова OpenRouter.
* **Автосохранение текстовых логов (`backend/exporter.py`):** при создании комнаты фиксируется `log_filename = YYYY-MM-DD_HH-MM_{ROOM_CODE}.txt`. После каждого завершённого хода (`REVIEW`) и при каждом переходе в `EPILOGUE` полный текстовый отчёт партии перезаписывается в `./data/logs/{log_filename}`.
* **REST:**
  * `POST /api/rooms` (`start_datetime`, `region`, `target_years`, `target_months`, `target_days`, `pvp_enabled`)
  * `GET /api/rooms/{code}/state?role=host|player&token=...`
  * `POST /api/rooms/{code}/join`, `PUT /api/rooms/{code}/profile`, `POST /api/rooms/{code}/leave`
  * `POST /api/rooms/{code}/squads`, `PUT /api/rooms/{code}/squads/{sid}`, `POST /api/rooms/{code}/squads/{sid}/kick`, `POST /api/rooms/{code}/squads/join`, `DELETE /api/rooms/{code}/squads/{sid}`
  * `POST /api/rooms/{code}/submit` (при готовности всех активных не-AFK запускается 5-секундный отсчёт)
  * `POST /api/rooms/{code}/host/action` (`start_game`, `next_turn`, `force_resolve`, `retry_resolve`, `toggle_afk`, `trigger_epilogue`, `continue_sandbox`, `set_step_hours`)
  * `GET /api/rooms/{code}/epilogue/secrets`
* **WS `/ws/{code}?role=host|player&token=...`:** события `state_updated`, `countdown_started`, `countdown_cancelled`, `rolls_ready` (санитизированные для `host`, полные свои для `player`), `error`.
* Маршруты `/info`, `/admin123`, `/api/rooms/{code}/admin`, `/api/rooms/{code}/admin/dev` возвращают `404`.
