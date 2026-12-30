from __future__ import annotations

import random

from backend.models import DecayResult, GameState, Season, TimeOfDay

SEASON_ORDER: tuple[Season, ...] = ("winter", "spring", "summer", "autumn")
SEASON_BASE_TEMP: dict[Season, int] = {
    "winter": -15,
    "spring": 8,
    "summer": 21,
    "autumn": 6,
}
HOURS_PER_SEASON = 90 * 24  # 2160 hours (90 game days)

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


def time_of_day_for_hour(hour: int) -> TimeOfDay:
    h = hour % 24
    if 6 <= h <= 11:
        return "morning"
    if 12 <= h <= 17:
        return "day"
    if 18 <= h <= 22:
        return "evening"
    return "night"


def format_display_date(start_hour: int, elapsed_hours: int) -> tuple[str, int]:
    """Return (display_date, hour_of_day). Game starts at elapsed_hours=4 -> День 1, start_hour:00."""
    hours_since_start = max(0, elapsed_hours - 4)
    total_hours = start_hour + hours_since_start
    day = (total_hours // 24) + 1
    hour = total_hours % 24
    return f"День {day}, {hour:02d}:00", hour


def _advance_season_if_needed(
    state: GameState,
    prev_elapsed: int,
    new_elapsed: int,
) -> bool:
    prev_idx = prev_elapsed // HOURS_PER_SEASON
    new_idx = new_elapsed // HOURS_PER_SEASON
    steps = new_idx - prev_idx
    if steps <= 0:
        return False
    cur = SEASON_ORDER.index(state.season)
    state.season = SEASON_ORDER[(cur + steps) % len(SEASON_ORDER)]
    return True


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

    # Spoilage is monotonic: rotten food does not become fresh when frost arrives.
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

    if 7 <= state.start_hour <= 22:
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
    """Advance elapsed_hours, update weather/season, and recompute 6 decay branches."""
    if step_hours < 0:
        raise ValueError("step_hours must be non-negative")

    generator = rng or random.Random()
    prev_elapsed = state.elapsed_hours
    new_elapsed = prev_elapsed + step_hours
    state.elapsed_hours = new_elapsed

    display_date, hour = format_display_date(state.start_hour, new_elapsed)
    state.display_date = display_date
    state.time_of_day = time_of_day_for_hour(hour)

    season_changed = _advance_season_if_needed(state, prev_elapsed, new_elapsed)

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

    # 6. fuels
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
    if state.temperature_c <= -10 and diesel_base != "dead":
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
