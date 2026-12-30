from __future__ import annotations

import random

from backend.decay import HOURS_PER_SEASON, advance_time_and_decay
from backend.events import EVENT_CATALOG, generate_dog_hint, maybe_pick_random_event
from backend.models import ActiveThreat, GameState, Location, Player


def _make_state(**kwargs) -> GameState:
    return GameState(
        room_code="DECAY1",
        start_hour=kwargs.get("start_hour", 17),
        elapsed_hours=kwargs.get("elapsed_hours", 4),
        season=kwargs.get("season", "summer"),
        temperature_c=kwargs.get("temperature_c", 18),
        locations=[Location(id="loc_1", name="Квартира")],
        players=[Player(id="p1", token="t1", name="Антон", location_id="loc_1")],
    )


def test_immediate_vs_background_transitions() -> None:
    # Step 4 -> 12h: grid unstable, internet degraded, local_fires (all BACKGROUND!)
    state = _make_state(start_hour=17, elapsed_hours=4, temperature_c=18)
    res1 = advance_time_and_decay(state, step_hours=8, update_weather=False)
    assert state.elapsed_hours == 12
    assert state.infrastructure.grid_power == "unstable"
    assert state.infrastructure.internet_cell == "degraded"
    assert "wrecked_traffic" in state.infrastructure.city_hazards
    assert "local_fires" in state.infrastructure.city_hazards
    assert res1.immediate_world_events == []
    assert res1.background_transitions  # populated silently

    # Step 12 -> 24h: grid offline (IMMEDIATE!), heating cooling & water low_pressure (BACKGROUND!)
    res2 = advance_time_and_decay(state, step_hours=12, update_weather=False)
    assert state.infrastructure.grid_power == "offline"
    assert state.infrastructure.heating == "cooling"
    assert state.infrastructure.tap_water == "low_pressure"
    assert len(res2.immediate_world_events) == 1
    assert "grid_power" in res2.immediate_world_events[0]

    # Step 24 -> 48h: heating offline & water offline (IMMEDIATE!), internet offline (BACKGROUND)
    res3 = advance_time_and_decay(state, step_hours=24, update_weather=False)
    assert state.infrastructure.heating == "offline"
    assert state.infrastructure.tap_water == "offline"
    assert state.infrastructure.internet_cell == "offline"
    assert len(res3.immediate_world_events) == 2
    assert any("heating" in e for e in res3.immediate_world_events)
    assert any("tap_water" in e for e in res3.immediate_world_events)


def test_winter_pipes_burst_diesel_gelled_lpg_and_frost_food() -> None:
    state = _make_state(start_hour=17, elapsed_hours=4, season="winter", temperature_c=-15)
    # Jump to 60h -> heating went offline at 32h, so 28h freezing without heat (not burst yet)
    advance_time_and_decay(state, step_hours=56, update_weather=False)
    assert state.infrastructure.heating == "offline"
    assert state.infrastructure.tap_water == "offline"
    assert state.infrastructure.fuel_diesel == "gelled"
    assert state.infrastructure.fuel_lpg == "low_evaporation_cold"
    # In frost (<= 0°C), food stays fresh up to 120h (at 60h still fresh!)
    assert state.infrastructure.food_status == "fresh"

    # Jump +30h -> 90h, total freezing without heat = 58h (> 48h) -> pipes_burst!
    res = advance_time_and_decay(state, step_hours=30, update_weather=False)
    assert state.infrastructure.tap_water == "pipes_burst"
    assert any("pipes_burst" in e for e in res.immediate_world_events)

    # Warming up later does NOT undo pipes_burst
    state.temperature_c = 10
    advance_time_and_decay(state, step_hours=10, update_weather=False)
    assert state.infrastructure.tap_water == "pipes_burst"
    assert state.infrastructure.fuel_diesel == "fresh"
    assert state.infrastructure.fuel_lpg == "viable"


def test_long_term_decay_hazards_and_season_rotation() -> None:
    # Start at hour 2 (night outside 7..22 -> no wrecked_traffic)
    state = _make_state(start_hour=2, elapsed_hours=4, season="summer", temperature_c=20)
    advance_time_and_decay(state, step_hours=24 * 6, update_weather=False)
    assert "wrecked_traffic" not in state.infrastructure.city_hazards
    assert "pests" in state.infrastructure.city_hazards
    assert state.infrastructure.food_status == "perishables_rotten"

    # Advance past 7d -> local_fires removed; past 30d -> feral_dogs
    advance_time_and_decay(state, step_hours=24 * 30, update_weather=False)
    assert "local_fires" not in state.infrastructure.city_hazards
    assert "feral_dogs" in state.infrastructure.city_hazards

    # Advance past 90d -> season flips summer -> autumn
    res = advance_time_and_decay(state, step_hours=HOURS_PER_SEASON, update_weather=False)
    assert res.season_changed is True
    assert state.season == "autumn"

    # Advance past 450d -> structural_decay, canned_only, gasoline dead
    advance_time_and_decay(state, step_hours=24 * 400, update_weather=False)
    assert "structural_decay" in state.infrastructure.city_hazards
    assert state.infrastructure.food_status == "canned_only"
    assert state.infrastructure.fuel_gasoline == "dead"


def test_food_spoilage_is_monotonic_when_frost_hits() -> None:
    state = _make_state(elapsed_hours=4, temperature_c=20)
    advance_time_and_decay(state, step_hours=24 * 6, update_weather=False)
    assert state.infrastructure.food_status == "perishables_rotten"
    state.temperature_c = -15
    advance_time_and_decay(state, step_hours=12, update_weather=False)
    assert state.infrastructure.food_status == "perishables_rotten"


def test_events_catalog_no_repeat_and_dog_hint() -> None:
    assert len(EVENT_CATALOG) == 9
    for tone in ("positive", "negative", "atmospheric"):
        assert len([e for e in EVENT_CATALOG if e.tone == tone]) == 3

    state = _make_state()
    state.last_event_id = "pos_1"
    rng = random.Random(7)
    picked = [maybe_pick_random_event(state, rng=rng, force=True) for _ in range(100)]
    assert all(e is not None and e.id != "pos_1" for e in picked)

    # Check empirical rate ~35%
    rng2 = random.Random(42)
    hits = sum(1 for _ in range(2000) if maybe_pick_random_event(state, rng=rng2) is not None)
    assert 0.30 <= hits / 2000 <= 0.40

    # Dog hint prioritizes threat in same location
    dog = Player(id="d1", token="td", entity_type="dog", name="x", dog_name="Рекс", location_id="loc_1")
    state.players.append(dog)
    state.active_threats.append(
        ActiveThreat(id="t1", description="Задымление на кухне", urgency="high", location_id="loc_1")
    )
    hint = generate_dog_hint(state, dog, rng=random.Random(1))
    assert "Задымление на кухне" in hint
