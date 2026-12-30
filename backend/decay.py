from __future__ import annotations

import random
from datetime import datetime, timedelta

from backend.models import DecayResult, GameState, Season, TimeOfDay

SEASON_BASE_TEMP: dict[Season, int] = {
    "winter": -15,
    "spring": 8,
    "summer": 21,
    "autumn": 6,
}

MONTHS_RU: tuple[str, ...] = (
    "",
    "января",
    "февраля",
    "марта",
    "апреля",
    "мая",
    "июня",
    "июля",
    "августа",
    "сентября",
    "октября",
    "ноября",
    "декабря",
)

DIESEL_GEL_TEMP_C = -30

_FOOD_RANK = {
    "fresh": 0,
    "perishables_spoiling": 1,
    "perishables_rotten": 2,
    "canned_only": 3,
}

_WEATHER_BY_SEASON: dict[Season, tuple[str, ...]] = {
    "winter": (
        "Сухой мороз, лёгкая позёмка",
        "Снегопад, слабый ветер",
        "Пасмурно, морозная дымка",
        "Ясно, колючий холод",
    ),
    "spring": (
        "Пасмурно, сырой ветер",
        "Переменная облачность, прохладно",
        "Моросящий дождь",
        "Ясно, талая сырость",
    ),
    "summer": (
        "Пасмурно, без осадков",
        "Ясно, лёгкий ветер",
        "Тёплый кратковременный дождь",
        "Облачно, душно",
    ),
    "autumn": (
        "Холодный дождь, низкие тучи",
        "Пасмурно, порывистый ветер",
        "Туманно и сыро",
        "Прохладно, переменная облачность",
    ),
}


def parse_iso_datetime(raw: str) -> datetime:
    """Parse ISO datetime string (YYYY-MM-DDTHH:MM or with seconds) into naive datetime."""
    cleaned = raw.strip().replace("Z", "")
    dt = datetime.fromisoformat(cleaned)
    return dt.replace(tzinfo=None)


def format_iso_datetime(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M")


def format_display_date(dt: datetime) -> str:
    """Format datetime in Russian, e.g. '15 декабря 2026, 20:00'."""
    return f"{dt.day} {MONTHS_RU[dt.month]} {dt.year}, {dt.hour:02d}:{dt.minute:02d}"


def season_for_month(month: int) -> Season:
    if month in (12, 1, 2):
        return "winter"
    if month in (3, 4, 5):
        return "spring"
    if month in (6, 7, 8):
        return "summer"
    return "autumn"


def time_of_day_for_hour(hour: int) -> TimeOfDay:
    h = hour % 24
    if 6 <= h <= 11:
        return "morning"
    if 12 <= h <= 17:
        return "day"
    if 18 <= h <= 22:
        return "evening"
    return "night"


def _pick_weather(season: Season, temperature_c: int, rng: random.Random) -> str:
    if temperature_c <= -20:
        return "Крепкий мороз, тишина и ясное небо"
    if season == "winter" and temperature_c > 0:
        return "Оттепель, мокрый снег"
    if season == "summer" and temperature_c >= 25:
        return "Ясно, жарко, сухой воздух"
    return rng.choice(_WEATHER_BY_SEASON[season])


def _compute_food_status(elapsed_hours: int, temperature_c: int, current: str) -> str:
    if temperature_c <= 0:
        if elapsed_hours < 120:
            candidate = "fresh"
        elif elapsed_hours < 336:
            candidate = "perishables_spoiling"
        elif elapsed_hours < 4320:
            candidate = "perishables_rotten"
        else:
            candidate = "canned_only"
    else:
        if elapsed_hours < 48:
            candidate = "fresh"
        elif elapsed_hours < 120:
            candidate = "perishables_spoiling"
        elif elapsed_hours < 4320:
            candidate = "perishables_rotten"
        else:
            candidate = "canned_only"

    if _FOOD_RANK[candidate] < _FOOD_RANK.get(current, 0):
        return current
    return candidate


def _update_city_hazards(state: GameState, elapsed_hours: int) -> list[str]:
    hazards = list(state.infrastructure.city_hazards)
    days = elapsed_hours / 24.0
    changes: list[str] = []

    def ensure_tag(tag: str) -> None:
        if tag not in hazards:
            hazards.append(tag)
            changes.append(f"city_hazards += {tag}")

    def remove_tag(tag: str) -> None:
        if tag in hazards:
            hazards.remove(tag)
            changes.append(f"city_hazards -= {tag}")

    start_hour = parse_iso_datetime(state.start_datetime).hour
    if 7 <= start_hour <= 22:
        ensure_tag("wrecked_traffic")

    if 12 <= elapsed_hours < 168:
        ensure_tag("local_fires")
    elif elapsed_hours >= 168:
        remove_tag("local_fires")

    if days >= 5 and state.temperature_c > 5:
        ensure_tag("pests")

    if days >= 30:
        ensure_tag("feral_dogs")

    if days >= 365:
        ensure_tag("structural_decay")

    state.infrastructure.city_hazards = hazards
    return changes


def advance_time_and_decay(
    state: GameState,
    step_hours: int,
    *,
    rng: random.Random | None = None,
    update_weather: bool = True,
) -> DecayResult:
    """Advance current_datetime & elapsed_hours, update weather/season, and recompute 6 decay branches."""
    if step_hours < 0:
        raise ValueError("step_hours must be non-negative")

    generator = rng or random.Random()
    prev_elapsed = state.elapsed_hours
    new_elapsed = prev_elapsed + step_hours
    state.elapsed_hours = new_elapsed

    prev_season = state.season
    current_dt = parse_iso_datetime(state.current_datetime) + timedelta(hours=step_hours)
    state.current_datetime = format_iso_datetime(current_dt)
    state.display_date = format_display_date(current_dt)
    state.time_of_day = time_of_day_for_hour(current_dt.hour)
    state.season = season_for_month(current_dt.month)
    season_changed = state.season != prev_season

    weather_changed = False
    if update_weather:
        new_temp = SEASON_BASE_TEMP[state.season] + generator.randint(-5, 5)
        new_weather = _pick_weather(state.season, new_temp, generator)
        if new_temp != state.temperature_c or new_weather != state.weather:
            weather_changed = True
        state.temperature_c = new_temp
        state.weather = new_weather

    infra = state.infrastructure
    prev_grid = infra.grid_power
    prev_net = infra.internet_cell
    prev_heat = infra.heating
    prev_water = infra.tap_water
    prev_food = infra.food_status
    prev_gas = infra.fuel_gasoline
    prev_diesel = infra.fuel_diesel
    prev_lpg = infra.fuel_lpg

    # 1. grid_power: online [0,8) -> unstable [8,20) -> offline [20+)
    if new_elapsed < 8:
        infra.grid_power = "online"
    elif new_elapsed < 20:
        infra.grid_power = "unstable"
    else:
        infra.grid_power = "offline"

    # 2. internet_cell: online [0,10) -> degraded [10,26) -> offline [26+)
    if new_elapsed < 10:
        infra.internet_cell = "online"
    elif new_elapsed < 26:
        infra.internet_cell = "degraded"
    else:
        infra.internet_cell = "offline"

    # 3. heating: online [0,20) -> cooling [20,32) -> offline [32+)
    if new_elapsed < 20:
        infra.heating = "online"
    elif new_elapsed < 32:
        infra.heating = "cooling"
    else:
        infra.heating = "offline"

    # 4. tap_water: online [0,20) -> low_pressure [20,44) -> offline [44+); pipes_burst if no heat & T<=-5 >48h
    if infra.heating == "offline" and state.temperature_c <= -5:
        if prev_heat == "offline":
            offline_cold_hours = step_hours
        else:
            offline_cold_hours = max(0, min(step_hours, new_elapsed - 32))
        state.freezing_without_heat_hours += offline_cold_hours
    elif state.temperature_c > -5:
        state.freezing_without_heat_hours = 0

    if prev_water == "pipes_burst" or (
        infra.heating == "offline"
        and state.temperature_c <= -5
        and state.freezing_without_heat_hours > 48
    ):
        infra.tap_water = "pipes_burst"
    elif new_elapsed < 20:
        infra.tap_water = "online"
    elif new_elapsed < 44:
        infra.tap_water = "low_pressure"
    else:
        infra.tap_water = "offline"

    # 5. food_status
    infra.food_status = _compute_food_status(
        new_elapsed, state.temperature_c, prev_food
    )  # type: ignore[assignment]

    # 6. fuels (diesel gels only at <= -30°C)
    days = new_elapsed / 24.0
    if days < 120:
        infra.fuel_gasoline = "fresh"
    elif days < 270:
        infra.fuel_gasoline = "degrading"
    elif days < 450:
        infra.fuel_gasoline = "unreliable"
    else:
        infra.fuel_gasoline = "dead"

    if days < 270:
        diesel_base = "fresh"
    elif days < 600:
        diesel_base = "degrading"
    else:
        diesel_base = "dead"
    if state.temperature_c <= DIESEL_GEL_TEMP_C and diesel_base != "dead":
        infra.fuel_diesel = "gelled"
    else:
        infra.fuel_diesel = diesel_base  # type: ignore[assignment]

    infra.fuel_lpg = "low_evaporation_cold" if state.temperature_c <= -5 else "viable"

    # Separate immediate vs background transitions
    immediate: list[str] = []
    background: list[str] = []

    if prev_grid != infra.grid_power:
        if infra.grid_power == "offline":
            immediate.append("В городе окончательно погасло электричество (grid_power -> offline).")
        else:
            background.append(f"grid_power: {prev_grid} -> {infra.grid_power}")

    if prev_net != infra.internet_cell:
        background.append(f"internet_cell: {prev_net} -> {infra.internet_cell}")

    if prev_heat != infra.heating:
        if infra.heating == "offline":
            immediate.append("Центральное отопление отключилось (heating -> offline).")
        else:
            background.append(f"heating: {prev_heat} -> {infra.heating}")

    if prev_water != infra.tap_water:
        if infra.tap_water == "pipes_burst":
            immediate.append("Водопроводные трубы перемёрзли и лопнули (tap_water -> pipes_burst).")
        elif infra.tap_water == "offline" and prev_water in ("online", "low_pressure"):
            immediate.append("Вода в кранах полностью пропала (tap_water -> offline).")
        else:
            background.append(f"tap_water: {prev_water} -> {infra.tap_water}")

    if prev_food != infra.food_status:
        background.append(f"food_status: {prev_food} -> {infra.food_status}")

    if prev_gas != infra.fuel_gasoline:
        background.append(f"fuel_gasoline: {prev_gas} -> {infra.fuel_gasoline}")

    if prev_diesel != infra.fuel_diesel:
        background.append(f"fuel_diesel: {prev_diesel} -> {infra.fuel_diesel}")

    if prev_lpg != infra.fuel_lpg:
        background.append(f"fuel_lpg: {prev_lpg} -> {infra.fuel_lpg}")

    background.extend(_update_city_hazards(state, new_elapsed))

    return DecayResult(
        immediate_world_events=immediate,
        background_transitions=background,
        weather_changed=weather_changed,
        season_changed=season_changed,
    )
