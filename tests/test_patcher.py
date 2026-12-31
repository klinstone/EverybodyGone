from __future__ import annotations

from backend.models import (
    ArbiterOutput,
    FactItem,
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
    CANON_FACTS_LIMIT,
    all_players_dead,
    apply_arbiter_output,
    apply_pre_arbiter_tick,
    strip_turn_prefixes,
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
        facts=[FactItem(text="Факт", visibility="public", visible_to_player_ids=[])],
        player_notes=[],
        chronicle_public_entry="",
        secret_log_entries=[],
        next_turn_hook_idea="",
    )
    base.update(overrides)
    return ArbiterOutput(**base)


def test_pre_arbiter_consumption_includes_afk_and_tracks_healed_injuries() -> None:
    state = GameState(
        room_code="PATCH2",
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
            Player(id="p2", token="t2", name="АФК-Олег", location_id="loc_tap", is_afk=True),
            Player(id="p3", token="t3", name="Боря", location_id="loc_well"),
        ],
    )

    healed: dict[str, list[str]] = {}
    consumed: list[str] = []
    apply_pre_arbiter_tick(state, step_hours=25, healed_out=healed, consumed_out=consumed)  # ceil(25/24) == 2 days
    loc_tap = next(l for l in state.locations if l.id == "loc_tap")
    loc_well = next(l for l in state.locations if l.id == "loc_well")

    # Both active players (including AFK p2) consume rations
    assert loc_tap.resources.food_rations == 6
    assert loc_tap.resources.water_rations == 6
    # Well water is free
    assert loc_well.resources.food_rations == 8
    assert loc_well.resources.water_rations == 5
    # Healed injury recorded
    assert healed == {"p1": ["Царапина"]}
    # Concise pre_tick_consumed report returned for Arbiter
    assert len(consumed) == 2
    assert any("loc_tap" in c and "еды: 4" in c and "воды: 4" in c for c in consumed)
    assert any("loc_well" in c and "бесплатный источник: well" in c for c in consumed)


def test_drop_carried_overflow_delta_clear_features_and_stash_dedup() -> None:
    state = GameState(
        room_code="INV02",
        locations=[
            Location(
                id="loc_1",
                name="Стартовая квартира",
                features=["Старое окно", "Дверь"],
                stash=["Фонарик", "Старая верёвка"],
            ),
            Location(id="loc_2", name="Соседний дом", features=["Погреб"]),
        ],
        players=[
            Player(
                id="p1",
                token="t1",
                name="Дима",
                location_id="loc_1",
                hp=90,
                stress=40,
                carried=[
                    "Аптечка автомобильная",
                    "Нож",
                    "Фонарик",
                    "Карта",
                    "Спички",
                    "Термос",
                    "Веревка",
                    "Фляга",
                ],
            )
        ],
    )

    out = _empty_arbiter(
        location_ops=[
            LocationOp(
                location_id="loc_1",
                clear_features=True,
                add_features=["Сгорело", "сгорело"],
                add_stash=["фонарик", "Лом", "лом"],
                remove_stash=["верёвка"],
            )
        ],
        player_ops=[
            PlayerOp(
                player_id="p1",
                hp_delta=-10,
                stress_delta=5,
                remove_carried=["аптечка"],
                drop_carried=["термос"],
                add_carried=["Бинты", "Консервы", "Радио"],
                add_injury_name="Порез",
                add_injury_severity="minor",
                add_injury_hours=24,
            )
        ],
    )
    report = apply_arbiter_output(state, out, step_hours=12, pre_healed_injuries={"p1": ["Ушиб"]})
    p1 = state.players[0]
    loc = state.locations[0]

    # clear_features + deduplicated add_features & add_stash
    assert loc.features == ["Сгорело"]
    assert "Старая верёвка" not in loc.stash
    # 'фонарик' deduped, 'лом' deduped, 'Термос' moved via drop_carried, 'Радио' overflowed!
    assert loc.stash == ["Фонарик", "Лом", "Термос", "Радио"]

    # carried stays at 8/8
    assert p1.carried == ["Нож", "Фонарик", "Карта", "Спички", "Веревка", "Фляга", "Бинты", "Консервы"]

    # PlayerTurnDelta accurately captures every change including items_overflowed with location name
    delta = state.last_player_deltas["p1"]
    assert delta.hp_delta == -10
    assert delta.hp_after == 80
    assert delta.stress_delta == 5
    assert delta.stress_after == 45
    assert delta.items_removed == ["Аптечка автомобильная"]
    assert delta.items_dropped == ["Термос"]
    assert delta.items_added == ["Бинты", "Консервы"]
    assert delta.items_overflowed == ["Радио (оставлен в: Стартовая квартира)"]
    assert delta.injuries_added == ["Порез"]
    assert delta.injuries_healed == ["Ушиб"]
    assert any("carried limit" in w for w in report.warnings)


def test_canon_facts_fifo_limit_35_and_prefix_dedup() -> None:
    assert CANON_FACTS_LIMIT == 35
    state = GameState(
        room_code="FIFO1",
        turn=12,
        canon_facts=[f"Факт {i}" for i in range(1, 36)],
        locations=[Location(id="loc_1", name="База")],
        players=[Player(id="p1", token="t1", name="Олег", location_id="loc_1")],
    )
    out = _empty_arbiter(
        add_canon_facts=["Новый факт 36", "Новый факт 37"],
        chronicle_public_entry="[Ход 12] [Ход 12] Тихая ночь.",
        secret_log_entries=["[Ход 11] [Ход 12] Тайный шаг."],
    )
    apply_arbiter_output(state, out, step_hours=4)

    # FIFO: oldest two evicted, newest two appended, total == 35
    assert len(state.canon_facts) == 35
    assert "Факт 1" not in state.canon_facts
    assert "Факт 2" not in state.canon_facts
    assert state.canon_facts[0] == "Факт 3"
    assert state.canon_facts[-2:] == ["Новый факт 36", "Новый факт 37"]

    # Turn prefix stripped before adding single [Ход 12]
    assert strip_turn_prefixes("[Ход 12] [Ход 12] Текст") == "Текст"
    assert state.chronicle_recent == ["[Ход 12] Тихая ночь."]
    assert state.secret_log == ["[Ход 12] Тайный шаг."]


def test_skill_up_blocked_under_168h_and_isolated_ops_and_permanent_death() -> None:
    state = GameState(
        room_code="SKILL2",
        locations=[Location(id="loc_1", name="База")],
        players=[
            Player(id="p1", token="t1", name="Катя", location_id="loc_1", skills=PlayerSkills(medicine=1))
        ],
    )
    apply_arbiter_output(
        state,
        _empty_arbiter(player_ops=[PlayerOp(player_id="p1", skill_up="medicine")]),
        step_hours=167,
    )
    assert state.players[0].skills.medicine == 1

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
    assert state.last_player_deltas["p1"].skills_upgraded == ["medicine"]

    # Isolated bad ops + permanent death
    report = apply_arbiter_output(
        state,
        _empty_arbiter(
            location_ops=[LocationOp(location_id="loc_missing", food_delta=10)],
            vehicle_ops=[VehicleOp(vehicle_id="veh_missing", fuel_pct=10)],
            threat_ops=[ThreatOp(action="resolve", threat_id="thr_missing")],
            player_ops=[
                PlayerOp(player_id="p_missing", hp_delta=-10),
                PlayerOp(player_id="p1", hp_delta=-100, set_status="dead"),
            ],
        ),
        step_hours=4,
    )
    assert report.skipped_ops == 4
    assert report.applied_ops == 1
    assert state.players[0].status == "dead"
    assert all_players_dead(state) is True


def test_heal_injuries_reduce_injury_hours_and_clear_on_death() -> None:
    state = GameState(
        room_code="HEAL01",
        locations=[Location(id="loc_1", name="Квартира")],
        players=[
            Player(
                id="p1",
                token="t1",
                name="Ира",
                location_id="loc_1",
                injuries=[
                    Injury(id="i1", name="Порез ладони", severity="minor", hours_remaining=24),
                    Injury(id="i2", name="Вывих щиколотки", severity="major", hours_remaining=20),
                    Injury(id="i3", name="Трещина ребра", severity="major", hours_remaining=72),
                ],
            ),
            Player(
                id="p2",
                token="t2",
                name="Олег",
                location_id="loc_1",
                hp=40,
                injuries=[
                    Injury(id="i1", name="Тяжёлый ожог", severity="critical", hours_remaining=120),
                ],
            ),
        ],
    )

    apply_arbiter_output(
        state,
        _empty_arbiter(
            player_ops=[
                PlayerOp(
                    player_id="p1",
                    heal_injuries=["порез"],  # fuzzy match
                    reduce_injury_hours=24,  # heals Вывих (20-24<=0), leaves Трещина (48h)
                ),
                PlayerOp(
                    player_id="p2",
                    hp_delta=-50,  # fatal -> clears injuries!
                ),
            ]
        ),
        step_hours=4,
    )

    p1, p2 = state.players
    assert [(i.name, i.hours_remaining) for i in p1.injuries] == [("Трещина ребра", 48)]
    assert state.last_player_deltas["p1"].injuries_healed == ["Порез ладони", "Вывих щиколотки"]
    assert p2.status == "dead"
    assert p2.hp == 0
    assert p2.injuries == []

    # Even if an already-dead player somehow carried injuries, pre_tick clears them
    p2.injuries = [Injury(id="ix", name="Остаток", severity="minor", hours_remaining=10)]
    apply_pre_arbiter_tick(state, step_hours=4)
    assert p2.injuries == []
