# SPEC.md — «Пустой мир» (MVP v1)

Многопользовательская веб-игра на выживание для компании 1–10 человек с ИИ-арбитром в формате «Общий экран (`/host`) + Смартфоны (`/play`)».

---

## 1. Концепция и инварианты сеттинга

1. **Сеттинг:** В один момент на всей Земле мгновенно исчезли абсолютно все люди, кроме участников партии. Животные, техника, здания и инфраструктура остались на месте.
2. **Абсолютное одиночество (жёсткий канон):** Других выживших людей в мире нет и появиться не может. В тексте запрещены любые намёки на живых людей (голоса в эфире, свежие костры, следы, «кто-то наблюдает»). Допустимые источники шума и дыма: автоматика, короткие замыкания, пожары от забытых приборов, животные, зацикленные записи.
3. **Канон по АЭС:** Современные реакторы глушатся автоматикой при потере персонала и сети; мгновенного «Чернобыля» в первые дни нет, риски локальны и растянуты во времени.
4. **Игроки отыгрывают самих себя:** Реальные имена/ники, возраст, пол (М/Ж — для корректного рода глаголов на русском), 1–3 черты (`traits`), опциональная личная цель (`personal_goal`), 6 прикладных навыков (`0..3`) и до 6 предметов на руках.
5. **Открытый мир:** Локации создаются динамически по мере перемещений игроков (город, дача, трасса, другой регион).
6. **Старт партии:** Хост задаёт стартовое время (например, `17:00`), сезон, регион, сложность, лимит ходов и PvP (вкл/выкл). Игра стартует на отметке `elapsed_hours = 4` (прошло 4 часа с исчезновения). Над Ходом 1 отображается короткий авто-пролог (все разошлись, заметили пустые улицы и пропажу близких, пережили первый шок и собрались в стартовой точке). У всех людей на старте `stress = 35`.
7. **Погибший игрок → Собака + Чутьё (упрощённо):**
   * На следующем ходу после гибели персонажа к группе прибивается брошенная собака. Игрок задаёт ей кличку (`dog_name`) и краткое описание (`dog_description`).
   * **Игровая условность:** собака **не кидает кубик**, не может получить критический провал и **не может умереть**. Действует строго в рамках физики животного (запахи, разведка, охрана, поиск, отвлечение; без машин, книг и техники).
   * **Чутьё:** каждый ход игрок-собака выбирает **одно из двух**: (а) получить на свой телефон скрытую подсказку о ближайшем риске/поломке инфраструктуры, ИЛИ (б) поддержать одного живого игрока **в той же локации**, дав ему бонус `+10` к броску `d100` (бонусы от нескольких собак не складываются).
   * Если погибли все игроки-люди — партия сразу переходит в `EPILOGUE`.

---

## 2. Стек и окружение

* **Бэкенд:** Python 3.12+, **FastAPI**, **Pydantic v2**, **SQLite** (`aiosqlite`, `WAL` mode), `httpx.AsyncClient`.
* **Фронтенд:** **React + TypeScript + Vite + Tailwind CSS**. В продакшене/Docker собирается в статику и раздаётся самим FastAPI на одном порту.
* **Реалтайм:** WebSockets + REST `GET /api/rooms/{code}/state` для восстановления после сна телефона.
* **Запуск:** 1 контейнер в `docker-compose.yml` + volume `./data:/app/data`. Строго `uvicorn --workers 1`.
* **Переменные окружения (`.env`):** Приложение должно запускаться, даже если в `.env` задан только `OPENROUTER_API_KEY` (для остальных — разумные дефолты):
  * `OPENROUTER_API_KEY` (обязательно)
  * `OPENROUTER_MODEL` (по умолчанию `deepseek/deepseek-v4.1-flash-1214`)
  * `OPENROUTER_FALLBACK_MODEL` (по умолчанию `deepseek/deepseek-v4.1-flash-1214`)
  * `OPENROUTER_EPILOGUE_MODEL` (по умолчанию совпадает с `OPENROUTER_FALLBACK_MODEL`)
  * `OPENROUTER_REASONING_EFFORT` (по умолчанию `low`)
  * `OPENROUTER_PROVIDERS` (опционально, CSV список провайдеров)
  * `PUBLIC_BASE_URL` (по умолчанию пусто → клиент использует `window.location.origin`; в Docker задаётся как `http://<LAN-IP>:8000` для QR-кода)

---

## 3. Маршруты (4 страницы)

### 3.1. `/host` — Общий экран (ТВ / монитор)
* **`LOBBY`:** QR-код на `${PUBLIC_BASE_URL}/play?room={code}`, код комнаты, настройки партии, карточки всех подключённых игроков (видны навыки и стартовые вещи, чтобы стол пресекал читерство).
* **`PLANNING`:**
  * На Ходе 1 сверху отображается блок авто-пролога.
  * Дата, время суток, сезон, погода, регион, **масштаб текущего хода** (например, `Ход 2 · Шаг: 12 часов`).
  * Активные отряды и статусы готовности игроков (тексты черновиков и секреты НЕ показываются).
  * Локации и машины: ресурсы локаций выводятся **округлёнными уровнями** (`В избытке` / `Хватает` / `Мало` / `Критично` / `Нет`), чтобы мелкая тайная кража не палилась точным числом.
  * Статус 6 веток инфраструктуры, активные угрозы и краткая хроника.
* **`RESOLVING`:** Как только броски сгенерированы, на экране сразу показываются выпавшие публичные `d100` (отрядов и соло-игроков; **секретные броски НЕ показываются**) + индикатор генерации хода.
* **`REVIEW`:** Заголовок, публичная сводка (100–140 слов), ключевые изменения, зацепка на следующий ход (`next_turn_hook`).
* **Компактная панель хоста:** выбор шага следующего хода (`4ч` / `12ч` / `1 день` / `3 дня` / `1 неделя` / `1 месяц`) + «Следующий ход», «Форсировать старт», «Отметить AFK», «Откатить ход» (возврат снапшота в `PLANNING`), «Завершить партию (Эпилог)».
* **`EPILOGUE`:** Одна структурированная страница (судьба группы → карточки всех живых и погибших игроков) + кнопка **«Показать все тайны»**, раскрывающая `secret_log`.
* **Изоляция:** на `/host` никогда не передаются `player.token`, `secret_log`, чужие `secret_intent` и секретные броски.

### 3.2. `/play` — Мобильный экран игрока
* `room_code`, `player_token` и текущий черновик ввода хранятся в `localStorage` (защита от блокировки экрана и обновления вкладки).
* **`LOBBY`:** Анкета (имя, возраст, пол М/Ж, 1–3 черты, опциональная личная цель, 6 навыков `0..3`, стартовые вещи на руках до 6 шт).
* **`PLANNING`:**
  * Блок отрядов: по умолчанию «Соло», кнопка «Создать отряд» (`squad_goal` до 120 симв.) или «Присоединиться».
  * Для участника отряда: быстрые кнопки роли (`Помогаю` / `За рулём` / `На стрёме` / `Ищу припасы`) + необязательное уточнение (до 200 симв.). Для Соло: обязательное поле действия (до 250 симв.).
  * Сворачиваемое поле **«Секретное действие»** (`secret_intent`, до 200 симв., с пометкой «даёт `-10` к основному броску»).
  * Кнопка «Подтвердить ход» (можно отменить готовность, пока ход не запущен).
* **`RESOLVING`:** Показывает свой основной бросок, а если заполнен `secret_intent` — **отдельный секретный бросок `d100` (виден ТОЛЬКО на этом телефоне)**.
* **`REVIEW`:** Личная заметка (`private_note`), итог секрета, карточка персонажа (`hp`, `stress`, `injuries`, `skills`, `carried`).
* **Режим собаки (`entity_type == "dog"`):** Ввод клички/описания при первом входе, поле действия животного (без кубика и секретов), переключатель «Чутьё» (`Подсказка о рисках` vs `Дать +10 союзнику [из той же локации]`).

### 3.3. `/info` — Справка
* Статическая страница на русском: суть мира и канон, отряды и секреты, шкала `d100`, прокачка навыков на длинных ходах, механика Собаки, список 6 систем инфраструктуры. Открывается по ссылке в шапке `/host` и `/play`.

### 3.4. `/admin123` — Панель отладки и соло-тестирования
* Полный сырой `GameState` JSON (включая точные числа ресурсов, `secret_log`, `canon_facts`).
* Лог всех ходов из таблицы `turns` (броски, сырые промпты/ответы Арбитра и Рассказчика, ошибки валидации, время и токены).
* **Инструменты соло-теста:** кнопка «Добавить тестового бота» (создаёт игрока с анкетой), «Автозаполнить и подтвердить заявки за всех ботов», быстрые ссылки для открытия `/play` от имени любого игрока.

---

## 4. Модель данных (Pydantic v2)

В LLM-схемах запрещены словари с динамическими ключами (`dict`) — только массивы типизированных объектов. Все модели наследуют `ConfigDict(extra="forbid")`.

```python
class ResourcePool(BaseModel):
    food_rations: int = 0       # В человеко-днях
    water_rations: int = 0      # В человеко-днях
    meds: int = 0               # Условные дозы/аптечки

class Vehicle(BaseModel):
    id: str                     # "veh_1"
    name: str                   # "Toyota RAV4"
    fuel_type: Literal["gasoline", "diesel", "lpg"]
    fuel_pct: int = 50          # 0..100
    condition: Literal["ok", "damaged", "broken"] = "ok"
    location_id: str

class Location(BaseModel):
    id: str                     # "loc_start"
    name: str                   # "Стартовая квартира"
    type: Literal["urban", "suburban", "rural", "wilderness", "transit"] = "urban"
    is_base: bool = False
    distance_note: str = "0 км (старт)"
    heat_source: Literal["central", "stove_wood", "gas_heater", "none"] = "central"
    water_source: Literal["tap", "well", "river", "rain_filter", "none"] = "tap"
    power_source: Literal["grid", "generator", "solar", "none"] = "grid"
    features: list[str] = []
    resources: ResourcePool = ResourcePool()
    stash: list[str] = []       # Строковый список вещей на локации
    notes: str = ""

class Injury(BaseModel):
    id: str                     # "inj_1"
    name: str
    severity: Literal["minor", "major", "critical"]
    hours_remaining: int        # Уменьшается кодом на step_hours каждый ход

class PlayerSkills(BaseModel):
    driving: int = 0            # 0..3
    medicine: int = 0
    mechanics: int = 0
    electronics: int = 0
    crafting: int = 0
    survival: int = 0

class Player(BaseModel):
    id: str                     # "p1"
    token: str                  # Приватный (НЕ передавать в LLM и /host)
    is_bot: bool = False
    entity_type: Literal["human", "dog"] = "human"
    name: str
    age: int | None = None
    gender: Literal["M", "F"] | None = None
    status: Literal["active", "incapacitated", "dead"] = "active"
    is_afk: bool = False
    location_id: str
    hp: int = 100               # 0..100
    stress: int = 35            # 0..100
    injuries: list[Injury] = []
    skills: PlayerSkills = PlayerSkills()
    traits: list[str] = []
    personal_goal: str | None = None
    carried: list[str] = []     # Лимит 6 слотов (излишки уходят в location.stash)
    # Поля для режима собаки:
    dog_name: str | None = None
    dog_description: str | None = None
    former_human_name: str | None = None

class Infrastructure(BaseModel):
    grid_power: Literal["online", "unstable", "offline"] = "online"
    internet_cell: Literal["online", "degraded", "offline"] = "online"
    tap_water: Literal["online", "low_pressure", "offline", "pipes_burst"] = "online"
    heating: Literal["online", "cooling", "offline"] = "online"
    food_status: Literal["fresh", "perishables_spoiling", "perishables_rotten", "canned_only"] = "fresh"
    fuel_gasoline: Literal["fresh", "degrading", "unreliable", "dead"] = "fresh"
    fuel_diesel: Literal["fresh", "degrading", "gelled", "dead"] = "fresh"
    fuel_lpg: Literal["viable", "low_evaporation_cold"] = "viable"
    city_hazards: list[str] = []  # Независимые активные теги: wrecked_traffic, local_fires, pests, feral_dogs, structural_decay

class ActiveThreat(BaseModel):
    id: str
    description: str
    urgency: Literal["low", "medium", "high"]
    location_id: str | None = None

class Squad(BaseModel):
    id: str
    creator_player_id: str
    goal_text: str

class PlayerSubmission(BaseModel):
    player_id: str
    squad_id: str | None = None
    role_tag: str | None = None
    action_text: str = ""
    secret_intent: str = ""
    dog_sense_mode: Literal["hint", "buff"] | None = None
    dog_sense_target_id: str | None = None
    is_ready: bool = False

class GameState(BaseModel):
    room_code: str
    turn: int = 0
    max_turns: int = 15
    turn_version: int = 0
    phase: Literal["LOBBY", "PLANNING", "RESOLVING", "REVIEW", "EPILOGUE"] = "LOBBY"
    difficulty: Literal["easy", "realistic", "hardcore"] = "realistic"
    pvp_enabled: bool = True
    prologue_text: str = ""

    # Время и среда
    start_hour: int = 17        # 0..23
    elapsed_hours: int = 4      # Старт через 4 часа после исчезновения
    current_step_hours: int = 4 # Масштаб текущего хода (выбирается до планирования)
    display_date: str = "День 1, 17:00"
    time_of_day: Literal["morning", "day", "evening", "night"] = "evening"
    season: Literal["winter", "spring", "summer", "autumn"] = "summer"
    region: str = "Томская область"
    weather: str = "Пасмурно, без осадков"
    temperature_c: int = 18

    infrastructure: Infrastructure = Infrastructure()
    knowledge_archives: list[str] = []
    locations: list[Location] = []
    vehicles: list[Vehicle] = []
    players: list[Player] = []
    active_threats: list[ActiveThreat] = []

    # Текущий ход (очищается после REVIEW -> PLANNING)
    squads: list[Squad] = []
    submissions: list[PlayerSubmission] = []
    last_public_rolls: list[dict] = []
    last_secret_rolls: dict[str, dict] = {}  # player_id -> roll info (НЕ отдавать на /host!)
    last_narrative: dict | None = None
    last_player_notes: dict[str, str] = {}   # player_id -> private_note
    last_dog_hints: dict[str, str] = {}      # dog_player_id -> hint

    # Память
    canon_facts: list[str] = []         # До 25 коротких неизменных фактов
    chronicle_recent: list[str] = []    # Подробно за последние 5 ходов
    chronicle_archive: list[str] = []   # Сжато за старые ходы
    secret_log: list[str] = []          # НИКОГДА не отдавать на /host и Рассказчику
    last_event_id: str | None = None
```

---

## 5. Игровая математика и детерминированный движок

### 5.1. Формула `d100` (собаки не кидают)

* **Сколько бросков:**
  * 1 общий `d100` на каждый **отряд** (используется состояние лидера + модификатор помощи).
  * 1 `d100` на каждого **соло-игрока** (человека).
  * 1 отдельный приватный `d100` на каждый непустой `secret_intent`.
  * 1 скрытый `defense_roll` (`d100`) для каждого активного человека — используется Арбитром ТОЛЬКО если против этого игрока совершено враждебное PvP-действие (даёт честный встречный бросок без отдельного шага Классификатора).
* **Расчёт:**
  * `N = random.randint(1, 100)` (натуральный бросок).
  * `M_mode`: `easy = +15`, `realistic = 0`, `hardcore = -15`.
  * `M_help` (для отряда): `+5` за каждого активного помощника, макс `+10`.
  * `M_state`: `-15` при наличии `major`/`critical` травмы, `-10` при `stress >= 70`.
  * `M_secret`: `-10` к основному броску игрока, если он указал `secret_intent`.
  * `M_dog`: `+10`, если собака в той же локации выбрала этого игрока целью «Чутья» (не складывается; для отряда действует, если баффнут любой участник).
  * `M_total = clamp(sum(M), -40, +40)`, `E = clamp(N + M_total, 1, 100)`.
* **Исход (`roll_band`):** криты **строго по натуральному броску `N`**:
  * `N <= 2` → `critical_fail` (жёсткий/нелепый провал; в смертельной сцене возможна гибель).
  * `N >= 99` → `critical_success` (идеальный результат + забавный реалистичный бонус; при заведомо летальном действии вроде выстрела в себя — реалистичное чудо, выживает с `critical` травмой и `hp <= 15`).
  * Иначе по `E`: `1..25` → `fail`, `26..45` → `fail_with_silver_lining`, `46..70` → `success_with_cost`, `71..100` → `success`.
* **Навыки и реализм:** Арбитр учитывает `skills` (`0..3`), возраст и `traits` контекстно. Тривиальные вещи удаются без риска, физически невозможные проваливаются даже при высоком `E`, заведомо летальные действия убивают при `N <= 98`.
* **Прокачка навыков:** Арбитр может поднять навык на `+1` (в пределах `0..3`) **только** на длинных ходах (`step_hours >= 168`, т.е. от 1 недели и выше) при наличии практики/справочников; код сервера жёстко режет любые попытки поднять навык на коротком ходу или более чем на `+1`.

### 5.2. 6 детерминированных веток «Часов распада»

Пересчитываются кодом при каждом сдвиге `elapsed_hours`:

1. **`grid_power`:** `online` (0–8ч) → `unstable` (8–20ч) → `offline` (20ч+).
2. **`internet_cell`:** `online` (0–10ч) → `degraded` (10–26ч) → `offline` (26ч+).
3. **`heating`:** `online` (0–20ч) → `cooling` (20–32ч) → `offline` (32ч+).
4. **`tap_water`:** `online` (0–20ч) → `low_pressure` (20–44ч) → `offline` (44ч+); если `heating == "offline"` и `temperature_c <= -5` более 48ч → `pipes_burst`.
5. **`food_status`:** `fresh` (0–48ч) → `perishables_spoiling` (2–5д; в мороз медленнее) → `perishables_rotten` (5д–180д) → `canned_only` (180д+).
6. **Топливо:**
   * `fuel_gasoline`: `fresh` (0–120д) → `degrading` (120–270д) → `unreliable` (270–450д) → `dead` (450д+).
   * `fuel_diesel`: `fresh` (0–270д) → `degrading` (270–600д) → `dead` (600д+); при `temperature_c <= -10` → `gelled`.
   * `fuel_lpg`: `viable` (при `temperature_c <= -5` → `low_evaporation_cold`).
* **Флаги `city_hazards` (добавляются независимо):** `wrecked_traffic` (если `start_hour` в `7..22`), `local_fires` (12ч–7д), `pests` (5д+, если `T > 5°C`), `feral_dogs` (30д+), `structural_decay` (365д+).
* **Ощутимые vs фоновые переходы:** в `immediate_world_events` попадают только переходы `grid_power -> offline`, `heating -> offline`, `tap_water -> offline/pipes_burst`. Остальные тихо обновляют `infrastructure` — Арбитру запрещено упоминать их, если действия игроков с ними не сталкивались.

### 5.3. Базовый расход ресурсов, погода и случайные события
* **Расход кодом ДО вызова Арбитра:** за ход списывается `ceil(step_hours / 24)` рационов еды и воды за каждого активного человека в локации (вода НЕ списывается, если `location.water_source in ("well", "river", "rain_filter")`). На длинных ходах (`>= 7` дней) на локациях без еды Арбитр обязан отразить добычу из действий игроков (чтобы не было ложной смерти от голода на складе).
* **Травмы кодом:** `injury.hours_remaining -= step_hours`, при `<= 0` травма удаляется. Если `hp <= 15` и `> 0` → `incapacitated`, если `hp <= 0` → `dead`.
* **Погода кодом:** базовая температура по сезону (`winter: -15`, `spring: 8`, `summer: 21`, `autumn: 6`) ± случайный сдвиг `(-5..+5)`. Сезон переключается каждые 90 игровых дней. Если игроки сменили регион, Арбитр может задать новую температуру.
* **Случайные события (простой модуль в Python):** шанс `35%` на ход (если не повторяет `last_event_id`). Тон (`positive` / `negative` / `atmospheric`) взвешен по `difficulty`. Выбирается 1 из 9 коротких директив (по 3 на тон) и передаётся Арбитру.

---

## 6. Двухшаговый LLM-пайплайн (OpenRouter)

### 6.1. Настройки OpenRouter (`llm_client.py`)
* `POST https://openrouter.ai/api/v1/chat/completions` через `httpx.AsyncClient`.
* `reasoning`: `{"effort": OPENROUTER_REASONING_EFFORT}` (по умолчанию `"low"`, НИКОГДА не `"medium"`).
* `max_tokens`: `16384`, `top_p`: `0.95`.
* `response_format`: `{"type": "json_schema", "json_schema": {"name": "...", "strict": true, "schema": ...}}` + `provider: {"require_parameters": true}`. Если провайдер вернул HTTP 400 на `strict: true` — автоматический откат на `{"type": "json_object"}` с проверкой через Pydantic.
* **Отказоустойчивость:** при ошибке парсинга или `finish_reason != "stop"` → 1 ретрай в ту же модель с текстом ошибки → затем 1 попытка в `OPENROUTER_FALLBACK_MODEL`.

### 6.2. Шаг 1 — Арбитр (`ArbiterOutput`)
Видит полный `GameState` (кроме `player.token`), `turn_context`, заявки игроков, броски `d100` (включая `defense_roll` и `secret_roll`) и директиву случайного события.

Раздельные типизированные списки операций (чтобы `strict: true` был простым и надёжным):

```python
class PlayerOp(BaseModel):
    player_id: str
    move_to_location_id: str | None = None
    hp_delta: int = 0
    stress_delta: int = 0
    add_carried: list[str] = []
    remove_carried: list[str] = []
    add_injury_name: str | None = None
    add_injury_severity: Literal["minor", "major", "critical"] | None = None
    add_injury_hours: int | None = None
    skill_up: Literal["driving", "medicine", "mechanics", "electronics", "crafting", "survival"] | None = None
    set_status: Literal["active", "incapacitated", "dead"] | None = None

class LocationOp(BaseModel):
    location_id: str            # Существующий или новый ID ("loc_...")
    is_new: bool = False
    name: str | None = None
    type: Literal["urban", "suburban", "rural", "wilderness", "transit"] | None = None
    distance_note: str | None = None
    is_base: bool | None = None
    heat_source: Literal["central", "stove_wood", "gas_heater", "none"] | None = None
    water_source: Literal["tap", "well", "river", "rain_filter", "none"] | None = None
    power_source: Literal["grid", "generator", "solar", "none"] | None = None
    food_delta: int = 0         # Только добыча (+) или внезапные потери (-)
    water_delta: int = 0
    meds_delta: int = 0
    add_stash: list[str] = []
    remove_stash: list[str] = []
    add_features: list[str] = []
    notes: str | None = None

class VehicleOp(BaseModel):
    vehicle_id: str
    is_new: bool = False
    name: str | None = None
    fuel_type: Literal["gasoline", "diesel", "lpg"] | None = None
    fuel_pct: int | None = None
    condition: Literal["ok", "damaged", "broken"] | None = None
    location_id: str | None = None

class ThreatOp(BaseModel):
    action: Literal["add", "resolve"]
    threat_id: str
    description: str | None = None
    urgency: Literal["low", "medium", "high"] | None = None
    location_id: str | None = None

class EnvironmentPatch(BaseModel):
    region: str | None = None
    weather: str | None = None
    temperature_c: int | None = None

class FactItem(BaseModel):
    text: str
    visibility: Literal["public", "private"]
    visible_to_player_ids: list[str]

class PlayerPrivateNote(BaseModel):
    player_id: str
    note: str                   # До 40 слов

class ArbiterOutput(BaseModel):
    reasoning_brief: str
    player_ops: list[PlayerOp]
    location_ops: list[LocationOp]
    vehicle_ops: list[VehicleOp]
    threat_ops: list[ThreatOp]
    add_archives: list[str]
    add_canon_facts: list[str]
    environment: EnvironmentPatch | None
    facts: list[FactItem]
    player_notes: list[PlayerPrivateNote]
    chronicle_public_entry: str
    secret_log_entries: list[str]
    next_turn_hook_idea: str
```

**Защита в патчере (`patcher.py`):**
* Каждая операция применяется изолированно (одна битая ссылка на ID логируется и пропускается, не ломая ход).
* `remove_carried` / `remove_stash` используют регистронезависимое сопоставление по подстроке, чтобы «аптечка» корректно находила «Аптечка автомобильная».
* Clamp: `hp`/`stress` в `0..100`, ресурсы `>= 0`, `carried` не более 6 слотов (излишки сбрасываются в `location.stash`).
* Собаке игнорируются любые попытки поставить `hp_delta < 0`, `add_injury` или `set_status = "dead"`.
* `skill_up` применяется, только если `step_hours >= 168` и текущий уровень `< 3`.

### 6.3. Шаг 2 — Рассказчик (`NarratorOutput`)
Получает **ТОЛЬКО** `facts` с `visibility == "public"`, текущий `region`/`weather`/`time_of_day`/`display_date`, `next_turn_hook_idea`, список имён и полов игроков (для рода глаголов) и последние 2 записи `chronicle_recent`. **Никогда не видит `secret_log`, `secret_intent` и `private` факты.**

```python
class NarratorOutput(BaseModel):
    headline: str               # До 8 слов
    public_summary: str         # 100–140 слов, живой русский язык
    next_turn_hook: str         # До 25 слов
```

### 6.4. Эпилог (`EpilogueOutput`)
Один вызов `OPENROUTER_EPILOGUE_MODEL` в конце игры.
```python
class PlayerEpilogue(BaseModel):
    player_id: str
    name: str
    fate: str                   # 2–4 предложения (учитывает живых, погибших и собак)

class EpilogueOutput(BaseModel):
    title: str
    group_fate: str             # 120–180 слов
    player_fates: list[PlayerEpilogue]
    secrets_revealed: list[str] # Краткая подборка главных тайн из secret_log
```

---

## 7. SQLite (2 таблицы), API и WebSocket

### 7.1. Хранилище (`backend/db.py`, `WAL` mode)
* `rooms (code PK, state_json, updated_at)`
* `turns (id PK, room_code, turn_number, state_before_json, actions_json, rolls_json, llm_trace_json, narrative_json, state_after_json, status, created_at)`
* `asyncio.Lock` на комнату в памяти; транзакция SQLite НИКОГДА не держится открытой во время запроса к OpenRouter.
* При старте сервера зависшие в `RESOLVING` комнаты автоматически откатываются в `PLANNING`.

### 7.2. Проекции (`backend/projections.py`)
`GET /api/rooms/{code}/state` возвращает DTO строго по роли:
* `host` — без `token`, `secret_log`, чужих `secret_intent`, `last_secret_rolls` и `last_player_notes`; ресурсы локаций заменены на округлённые уровни (`empty` / `critical` / `low` / `enough` / `abundant`).
* `player` — всё из `host` + свой `carried`, свой `last_player_notes[pid]` и свой `last_secret_rolls[pid]`.
* `dog` — всё из `host` + свой `last_dog_hints[pid]`.
* `admin` — полный сырой `GameState` + список `turns` с `llm_trace_json`.

### 7.3. REST & WS
* `POST /api/rooms` — создать комнату.
* `GET /api/rooms/{code}/state` — получить проекцию (`?role=host|player|admin&token=...`).
* `POST /api/rooms/{code}/join` — войти игроком, получить `player_id` и `token`.
* `PUT /api/rooms/{code}/profile` — сохранить анкету или кличку собаки.
* `POST /api/rooms/{code}/squads` / `DELETE /api/rooms/{code}/squads/{sid}` — отряды.
* `POST /api/rooms/{code}/submit` — отправить/изменить заявку и флаг `is_ready` (если все активные не-AFK готовы → автозапуск `RESOLVING`).
* `POST /api/rooms/{code}/host/action` — `start_game`, `next_turn` (с `step_hours`), `force_resolve`, `rollback_turn`, `toggle_afk`, `trigger_epilogue`.
* `POST /api/rooms/{code}/admin/dev` — `add_bot`, `autofill_bots`.
* `WS /ws/{code}?role=host|player|admin&token=...` — события: `state_updated`, `rolls_ready` (публичные всем, секретный строго на сокет владельца), `error`.

---

## 8. План разработки (3 этапа)

* **Этап 1 — Ядро, 2-шаговый LLM-пайплайн и CLI-тест:** структура проекта, `models.py`, `dice.py`, `decay.py`, `events.py`, `patcher.py`, `llm_client.py`, `pipeline.py`, промпты `backend/prompts/` (`arbiter.txt`, `narrator.txt`, `epilogue.txt`), `backend/cli_playtest.py` (`--mock` и реальный API) + `pytest`.
* **Этап 2 — SQLite, `RoomManager`, проекции и FastAPI + WS:** `db.py`, `projections.py`, `room_manager.py` (конечный автомат, откат хода, смерть → собака, гибель всех → эпилог), `main.py` (REST + WS + SPA static) + интеграционные `pytest` (включая проверку отсутствия утечки секретов).
* **Этап 3 — React-фронтенд (`/host`, `/play`, `/info`, `/admin123`) и Docker Compose:** тёмный адаптивный интерфейс на русском, multi-stage `Dockerfile`, `docker-compose.yml`, `.env.example`, проверка `npm run build` и сквозной тест.