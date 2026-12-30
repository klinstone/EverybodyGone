from __future__ import annotations

from backend.models import (
    ArbiterOutput,
    GameState,
    Injury,
    Location,
    LocationOp,
    Player,
    PlayerOp,
    PlayerSkills,
    ResourcePool,
    ThreatOp,
    VehicleOp,
)
from backend.patcher import (
    all_humans_dead,
    apply_arbiter_output,
    apply_pre_arbiter_tick,
    spawn_dogs_for_dead_players,
)


def _empty_arbiter(**overrides) -> ArbiterOutput:
    base = dict(
        reasoning_brief="ok",
        player_ops=[],
        location_ops=[],
        vehicle_ops=[],
        threat_ops=[],
        add_archives=[],
        add_canon_facts=[],
        environment=None,
        facts=[],
        player_notes=[],
        chronicle_public_entry="",
        secret_log_entries=[],
        next_turn_hook_idea="",
    )
    base.update(overrides)
    return ArbiterOutput(**base)


def test_pre_arbiter_consumption_free_water_and_injury_timers() -> None:
    state = GameState(
        room_code="PATCH1",
        locations=[
            Location(
                id="loc_tap",
                name="Квартира",
                water_source="tap",
                resources=ResourcePool(food_rations=10, water_rations=10, meds=1),
            ),
            Location(
                id="loc_well",
                name="Дача",
                water_source="well",
                resources=ResourcePool(food_rations=10, water_rations=5, meds=1),
            ),
        ],
        players=[
            Player(
                id="p1",
                token="t1",
                name="Аня",
                location_id="loc_tap",
                injuries=[
                    Injury(id="i1", name="Царапина", severity="minor", hours_remaining=12),
                    Injury(id="i2", name="Ушиб", severity="major", hours_remaining=48),
                ],
            ),
            Player(id="p2", token="t2", name="Боря", location_id="loc_well"),
            Player(id="d1", token="td", entity_type="dog", name="x", dog_name="Рекс", location_id="loc_tap"),
        ],
    )

    apply_pre_arbiter_tick(state, step_hours=25)  # ceil(25/24) == 2 days
    loc_tap = next(l for l in state.locations if l.id == "loc_tap")
    loc_well = next(l for l in state.locations if l.id == "loc_well")
    p1 = next(p for p in state.players if p.id == "p1")

    # Dog does NOT consume food or water
    assert loc_tap.resources.food_rations == 8
    assert loc_tap.resources.water_rations == 8
    # Well provides free water
    assert loc_well.resources.food_rations == 8
    assert loc_well.resources.water_rations == 5
    # Injury timer ticked: minor expired, major has 23h left
    assert [i.id for i in p1.injuries] == ["i2"]
    assert p1.injuries[0].hours_remaining == 23


def test_dog_immortality_and_animal_guards() -> None:
    state = GameState(
        room_code="DOG01",
        locations=[Location(id="loc_1", name="Двор")],
        players=[
            Player(id="d1", token="td", entity_type="dog", name="x", dog_name="Рекс", location_id="loc_1")
        ],
    )
    out = _empty_arbiter(
        player_ops=[
            PlayerOp(
                player_id="d1",
                hp_delta=-999,
                set_status="dead",
                add_injury_name="Перелом",
                add_injury_severity="critical",
                add_injury_hours=100,
                skill_up="survival",
                add_carried=["Топор"],
            )
        ]
    )
    report = apply_arbiter_output(state, out, step_hours=168)
    dog = state.players[0]
    assert dog.status == "active"
    assert dog.hp == 100  # SPEC.md §6.2: hp_delta < 0 is ignored completely for dogs
    assert dog.injuries == []
    assert dog.skills.survival == 0
    assert dog.carried == []
    assert report.newly_dead_player_ids == []
    assert len(report.warnings) >= 5


def test_carried_limit_overflow_and_fuzzy_removal() -> None:
    state = GameState(
        room_code="INV01",
        locations=[Location(id="loc_1", name="База", stash=["Старая верёвка"])],
        players=[
            Player(
                id="p1",
                token="t1",
                name="Дима",
                location_id="loc_1",
                carried=["Аптечка автомобильная", "Нож", "Фонарик", "Карта", "Спички"],
            )
        ],
    )
    out = _empty_arbiter(
        player_ops=[
            PlayerOp(
                player_id="p1",
                remove_carried=["аптечка"],
                add_carried=["Бинты", "Консервы", "Радио", "Термос"],
            )
        ],
        location_ops=[
            LocationOp(location_id="loc_1", remove_stash=["верёвка"])
        ],
    )
    report = apply_arbiter_output(state, out, step_hours=12)
    p1 = state.players[0]
    loc = state.locations[0]

    assert "Аптечка автомобильная" not in p1.carried
    assert len(p1.carried) == 6
    assert p1.carried == ["Нож", "Фонарик", "Карта", "Спички", "Бинты", "Консервы"]
    assert loc.stash == ["Радио", "Термос"]
    assert any("carried limit" in w for w in report.warnings)


def test_skill_up_blocked_under_168h_and_capped_at_plus_one() -> None:
    state = GameState(
        room_code="SKILL1",
        locations=[Location(id="loc_1", name="База")],
        players=[
            Player(id="p1", token="t1", name="Катя", location_id="loc_1", skills=PlayerSkills(medicine=1))
        ],
    )
    # Short turn (167h < 168h): strictly blocked!
    apply_arbiter_output(
        state,
        _empty_arbiter(player_ops=[PlayerOp(player_id="p1", skill_up="medicine")]),
        step_hours=167,
    )
    assert state.players[0].skills.medicine == 1

    # Long turn (168h) with duplicate skill_up ops: ONLY +1 allowed!
    apply_arbiter_output(
        state,
        _empty_arbiter(
            player_ops=[
                PlayerOp(player_id="p1", skill_up="medicine"),
                PlayerOp(player_id="p1", skill_up="medicine"),
            ]
        ),
        step_hours=168,
    )
    assert state.players[0].skills.medicine == 2


def test_isolated_ops_and_dead_to_dog_lifecycle() -> None:
    state = GameState(
        room_code="ISO01",
        locations=[Location(id="loc_1", name="Квартира")],
        players=[Player(id="p1", token="t1", name="Олег", location_id="loc_1")],
    )
    out = _empty_arbiter(
        location_ops=[LocationOp(location_id="loc_missing", food_delta=10)],
        vehicle_ops=[VehicleOp(vehicle_id="veh_missing", fuel_pct=10)],
        threat_ops=[ThreatOp(action="resolve", threat_id="thr_missing")],
        player_ops=[
            PlayerOp(player_id="p_missing", hp_delta=-10),
            PlayerOp(player_id="p1", hp_delta=-100, set_status="dead"),
        ],
    )
    report = apply_arbiter_output(state, out, step_hours=4)
    assert report.skipped_ops == 4
    assert report.applied_ops == 1
    assert state.players[0].status == "dead"
    assert all_humans_dead(state) is True

    converted = spawn_dogs_for_dead_players(state)
    assert converted == ["p1"]
    assert state.players[0].entity_type == "dog"
    assert state.players[0].status == "active"
    assert state.players[0].former_human_name == "Олег"
