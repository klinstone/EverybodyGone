from __future__ import annotations

import random

from backend.decay import advance_time_and_decay, season_for_month
from backend.events import COMPLICATION_CATALOG, EVENT_CATALOG, maybe_pick_random_event, pick_complication_hints
from backend.models import GameState, Location, Player, RollModifiers, RollResult, TurnRolls


def _make_state(**kwargs) -> GameState:
    return GameState(
        room_code="DECAY2",
        start_datetime=kwargs.get("start_datetime", "2026-07-15T17:00"),
        current_datetime=kwargs.get("current_datetime", kwargs.get("start_datetime", "2026-07-15T17:00")),
        elapsed_hours=kwargs.get("elapsed_hours", 4),
        season=kwargs.get("season", "summer"),
        temperature_c=kwargs.get("temperature_c", 18),
        locations=[Location(id="loc_1", name="Квартира")],
        players=[Player(id="p1", token="t1", name="Антон", location_id="loc_1")],
    )


def test_concrete_datetime_season_by_month_and_russian_display() -> None:
    assert season_for_month(12) == "winter"
    assert season_for_month(1) == "winter"
    assert season_for_month(3) == "spring"
    assert season_for_month(7) == "summer"
    assert season_for_month(10) == "autumn"

    state = _make_state(start_datetime="2026-12-30T20:00", season="winter", temperature_c=-15)
    # +72h -> 2 января 2027, 20:00 (still winter)
    res1 = advance_time_and_decay(state, step_hours=72, update_weather=False)
    assert state.current_datetime == "2027-01-02T20:00"
    assert state.display_date == "2 января 2027, 20:00"
    assert state.season == "winter"
    assert res1.season_changed is False

    # +60 days (1440h) -> 3 марта 2027, 20:00 (spring!)
    res2 = advance_time_and_decay(state, step_hours=60 * 24, update_weather=False)
    assert state.current_datetime == "2027-03-03T20:00"
    assert state.display_date == "3 марта 2027, 20:00"
    assert state.season == "spring"
    assert res2.season_changed is True


def test_diesel_gels_only_at_minus_30_and_pipes_burst() -> None:
    state = _make_state(start_datetime="2026-12-15T20:00", elapsed_hours=4, season="winter", temperature_c=-29)
    # At -29°C diesel MUST stay fresh!
    advance_time_and_decay(state, step_hours=56, update_weather=False)
    assert state.infrastructure.heating == "offline"
    assert state.infrastructure.tap_water == "offline"
    assert state.infrastructure.fuel_diesel == "fresh"
    assert state.infrastructure.fuel_lpg == "low_evaporation_cold"
    assert state.infrastructure.food_status == "fresh"

    # Drop to -30°C and advance +30h -> diesel gels AND pipes burst (>48h without heat)
    state.temperature_c = -30
    res = advance_time_and_decay(state, step_hours=30, update_weather=False)
    assert state.infrastructure.fuel_diesel == "gelled"
    assert state.infrastructure.tap_water == "pipes_burst"
    assert any("pipes_burst" in e for e in res.immediate_world_events)

    # Warming up un-gels diesel but does NOT undo pipes_burst
    state.temperature_c = 10
    advance_time_and_decay(state, step_hours=10, update_weather=False)
    assert state.infrastructure.fuel_diesel == "fresh"
    assert state.infrastructure.tap_water == "pipes_burst"


def test_immediate_vs_background_and_long_term_hazards() -> None:
    state = _make_state(start_datetime="2026-07-01T02:00", elapsed_hours=4, temperature_c=20)
    res1 = advance_time_and_decay(state, step_hours=8, update_weather=False)
    assert state.infrastructure.grid_power == "unstable"
    assert "wrecked_traffic" not in state.infrastructure.city_hazards
    assert "local_fires" in state.infrastructure.city_hazards
    assert res1.immediate_world_events == []
    # infra_changes records both changed branch fields and newly added hazard tags
    ch_fields = {(c.field, c.before, c.after) for c in res1.infra_changes}
    assert ("grid_power", "online", "unstable") in ch_fields
    assert ("city_hazards", "", "local_fires") in ch_fields

    # Small step with no state changes -> infra_changes is empty
    steady_state = _make_state(start_datetime="2026-07-01T02:00", elapsed_hours=4, temperature_c=20)
    steady_res = advance_time_and_decay(steady_state, step_hours=1, update_weather=False)
    assert steady_res.infra_changes == []

    res2 = advance_time_and_decay(state, step_hours=12, update_weather=False)
    assert state.infrastructure.grid_power == "offline"
    assert len(res2.immediate_world_events) == 1

    advance_time_and_decay(state, step_hours=24 * 6, update_weather=False)
    assert "pests" in state.infrastructure.city_hazards
    assert state.infrastructure.food_status == "perishables_rotten"

    advance_time_and_decay(state, step_hours=24 * 30, update_weather=False)
    assert "local_fires" not in state.infrastructure.city_hazards
    assert "feral_dogs" in state.infrastructure.city_hazards

    advance_time_and_decay(state, step_hours=24 * 430, update_weather=False)
    assert "structural_decay" in state.infrastructure.city_hazards
    assert state.infrastructure.food_status == "canned_only"
    assert state.infrastructure.fuel_gasoline == "dead"


def test_events_no_repeat_and_complication_hints() -> None:
    assert len(EVENT_CATALOG) == 9
    assert len(COMPLICATION_CATALOG) == 12

    state = _make_state(last_event_id="pos_1")
    state.last_event_id = "pos_1"
    rng = random.Random(7)
    picked = [maybe_pick_random_event(state, rng=rng, force=True) for _ in range(100)]
    assert all(e is not None and e.id != "pos_1" for e in picked)

    # All pure successes -> NO complication hints
    good_rolls = TurnRolls(
        public_rolls=[
            RollResult(
                roll_id="r1",
                kind="solo",
                natural_roll=80,
                modifiers=RollModifiers(),
                modifier_total=0,
                effective_roll=80,
                roll_band="success",
            )
        ]
    )
    ids_none, hints_none = pick_complication_hints(state, good_rolls, rng=random.Random(1))
    assert ids_none == []
    assert hints_none == []

    # Fail / success_with_cost -> 2 distinct hints, never repeating previous turn IDs
    bad_rolls = TurnRolls(
        public_rolls=[
            RollResult(
                roll_id="r2",
                kind="solo",
                natural_roll=30,
                modifiers=RollModifiers(),
                modifier_total=0,
                effective_roll=30,
                roll_band="fail_with_silver_lining",
            )
        ]
    )
    state.last_complication_ids = ["comp_wear", "comp_time"]
    ids, hints = pick_complication_hints(state, bad_rolls, rng=random.Random(42))
    assert len(ids) == 2
    assert len(hints) == 2
    assert len(set(ids)) == 2
    assert "comp_wear" not in ids
    assert "comp_time" not in ids
