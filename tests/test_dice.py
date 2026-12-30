from __future__ import annotations

import random

from backend.dice import roll_single_d100, roll_turn_dice
from backend.models import (
    GameState,
    Injury,
    Location,
    Player,
    PlayerSubmission,
    RollModifiers,
    Squad,
)


def test_hardcore_with_injury_and_stress_crit_fail_is_exact_2_percent() -> None:
    # M_mode=-15, M_state=-15 (major injury) -10 (stress>=70) => M_total = -40
    mods = RollModifiers(mode=-15, state=-25)
    results = [
        roll_single_d100(
            roll_id=f"r_{n}",
            kind="solo",
            natural_roll=n,
            modifiers=mods,
            is_public=True,
        )
        for n in range(1, 101)
    ]

    crit_fails = [r for r in results if r.roll_band == "critical_fail"]
    crit_successes = [r for r in results if r.roll_band == "critical_success"]

    assert [r.natural_roll for r in crit_fails] == [1, 2]
    assert len(crit_fails) / len(results) == 0.02
    assert [r.natural_roll for r in crit_successes] == [99, 100]
    assert len(crit_successes) / len(results) == 0.02
    assert all(r.modifier_total == -40 for r in results)
    # Effective roll clamped to 1 must NOT turn natural_roll 3..41 into critical_fail
    assert all(r.roll_band == "fail" for r in results if 3 <= r.natural_roll <= 65)


def test_easy_with_max_bonuses_keeps_crit_rates_exact() -> None:
    mods = RollModifiers(mode=15, help=10, dog=10)
    results = [
        roll_single_d100(
            roll_id=f"r_{n}",
            kind="squad",
            natural_roll=n,
            modifiers=mods,
            is_public=True,
        )
        for n in range(1, 101)
    ]
    assert [r.natural_roll for r in results if r.roll_band == "critical_fail"] == [1, 2]
    assert [r.natural_roll for r in results if r.roll_band == "critical_success"] == [99, 100]


def test_squad_solo_secret_defense_and_dog_rules() -> None:
    state = GameState(
        room_code="DICE01",
        difficulty="hardcore",
        pvp_enabled=True,
        locations=[
            Location(id="loc_a", name="Квартира"),
            Location(id="loc_b", name="Гараж"),
        ],
        players=[
            Player(
                id="p1",
                token="t1",
                name="Лидер",
                location_id="loc_a",
                stress=75,
                injuries=[Injury(id="i1", name="Перелом", severity="major", hours_remaining=48)],
            ),
            Player(id="p2", token="t2", name="Помощник 1", location_id="loc_a"),
            Player(id="p3", token="t3", name="Помощник 2", location_id="loc_a"),
            Player(id="p4", token="t4", name="Помощник 3", location_id="loc_a"),
            Player(id="p5", token="t5", name="Соло", location_id="loc_b"),
            # Two dogs in loc_a -> buff must NOT stack!
            Player(id="d1", token="td1", entity_type="dog", name="x", dog_name="Рекс", location_id="loc_a"),
            Player(id="d2", token="td2", entity_type="dog", name="y", dog_name="Лапа", location_id="loc_a"),
            # Dog in loc_a trying to buff p5 in loc_b -> must NOT apply!
            Player(id="d3", token="td3", entity_type="dog", name="z", dog_name="Барон", location_id="loc_a"),
        ],
        squads=[Squad(id="sq1", creator_player_id="p1", goal_text="Прорыв")],
        submissions=[
            PlayerSubmission(player_id="p1", squad_id="sq1", secret_intent="Прячу патрон"),
            PlayerSubmission(player_id="p2", squad_id="sq1"),
            PlayerSubmission(player_id="p3", squad_id="sq1"),
            PlayerSubmission(player_id="p4", squad_id="sq1"),
            PlayerSubmission(player_id="p5", action_text="Вскрываю гараж", secret_intent="Забираю ключи"),
            PlayerSubmission(player_id="d1", dog_sense_mode="buff", dog_sense_target_id="p1"),
            PlayerSubmission(player_id="d2", dog_sense_mode="buff", dog_sense_target_id="p2"),
            PlayerSubmission(player_id="d3", dog_sense_mode="buff", dog_sense_target_id="p5"),
        ],
    )

    rolls = roll_turn_dice(state, rng=random.Random(123))

    # 1 squad roll + 1 solo roll = 2 public rolls; dogs never roll
    assert len(rolls.public_rolls) == 2
    sq_roll = next(r for r in rolls.public_rolls if r.kind == "squad")
    solo_roll = next(r for r in rolls.public_rolls if r.kind == "solo")

    # Squad: mode=-15, help=+10 (capped for 3 helpers), state=-25 (major+stress>=70), secret=-10, dog=+10 (non-stacking)
    # raw=-30 => clamped -30
    assert sq_roll.modifiers.mode == -15
    assert sq_roll.modifiers.help == 10
    assert sq_roll.modifiers.state == -25
    assert sq_roll.modifiers.secret == -10
    assert sq_roll.modifiers.dog == 10
    assert sq_roll.modifier_total == -30
    assert sq_roll.is_public is True

    # Solo p5: dog d3 is in DIFFERENT location so dog bonus must be 0
    assert solo_roll.modifiers.dog == 0
    assert solo_roll.modifiers.secret == -10

    # Secret rolls: p1 and p5 only; NO M_secret penalty on secret roll itself
    assert set(rolls.secret_rolls.keys()) == {"p1", "p5"}
    assert all(r.is_public is False and r.modifiers.secret == 0 for r in rolls.secret_rolls.values())

    # Defense rolls: active humans p1..p5 only (NOT dogs d1..d3)
    assert set(rolls.defense_rolls.keys()) == {"p1", "p2", "p3", "p4", "p5"}
    assert all(r.is_public is False for r in rolls.defense_rolls.values())


def test_no_defense_rolls_when_pvp_disabled() -> None:
    state = GameState(
        room_code="NOPVP1",
        pvp_enabled=False,
        locations=[Location(id="loc_a", name="Квартира")],
        players=[Player(id="p1", token="t1", name="Аня", location_id="loc_a")],
        submissions=[PlayerSubmission(player_id="p1", action_text="Отдыхаю")],
    )
    rolls = roll_turn_dice(state, rng=random.Random(1))
    assert rolls.defense_rolls == {}
    assert len(rolls.public_rolls) == 1
