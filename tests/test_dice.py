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


def test_crit_rates_remain_exact_2_percent_under_extreme_modifiers() -> None:
    # Worst state (-15 major + -10 stress) + large secret penalty (-15) => -40
    mods_low = RollModifiers(state=-25, secret=-15)
    results_low = [
        roll_single_d100(
            roll_id=f"r_{n}",
            kind="solo",
            natural_roll=n,
            modifiers=mods_low,
            is_public=True,
        )
        for n in range(1, 101)
    ]
    assert [r.natural_roll for r in results_low if r.roll_band == "critical_fail"] == [1, 2]
    assert [r.natural_roll for r in results_low if r.roll_band == "critical_success"] == [99, 100]
    assert all(r.roll_band == "fail" for r in results_low if 3 <= r.natural_roll <= 65)

    # Large squad bonus without artificial +10 cap
    mods_high = RollModifiers(help=15)
    results_high = [
        roll_single_d100(
            roll_id=f"h_{n}",
            kind="squad",
            natural_roll=n,
            modifiers=mods_high,
            is_public=True,
        )
        for n in range(1, 101)
    ]
    assert [r.natural_roll for r in results_high if r.roll_band == "critical_fail"] == [1, 2]
    assert [r.natural_roll for r in results_high if r.roll_band == "critical_success"] == [99, 100]
    assert results_high[49].modifier_total == 15
    assert results_high[49].effective_roll == 65


def test_squad_plus3_minus3_no_cap_solo_minus10_and_afk_skipped() -> None:
    state = GameState(
        room_code="DICE02",
        pvp_enabled=True,
        locations=[Location(id="loc_a", name="Квартира")],
        players=[
            Player(
                id="p1",
                token="t1",
                name="Лидер",
                location_id="loc_a",
                stress=75,
                injuries=[Injury(id="i1", name="Перелом", severity="major", hours_remaining=48)],
            ),
            Player(id="p2", token="t2", name="П2", location_id="loc_a"),
            Player(id="p3", token="t3", name="П3", location_id="loc_a"),
            Player(id="p4", token="t4", name="П4", location_id="loc_a"),
            Player(id="p5", token="t5", name="П5", location_id="loc_a"),
            Player(id="p6", token="t6", name="П6", location_id="loc_a"),
            Player(id="p7", token="t7", name="Соло", location_id="loc_a"),
            Player(id="p8", token="t8", name="АФК", location_id="loc_a", is_afk=True),
        ],
        squads=[Squad(id="sq1", creator_player_id="p1", goal_text="Прорыв")],
        submissions=[
            PlayerSubmission(player_id="p1", squad_id="sq1", secret_intent="Тайна 1", is_ready=True),
            PlayerSubmission(player_id="p2", squad_id="sq1", secret_intent="Тайна 2", is_ready=True),
            PlayerSubmission(player_id="p3", squad_id="sq1", is_ready=True),
            PlayerSubmission(player_id="p4", squad_id="sq1", is_ready=True),
            PlayerSubmission(player_id="p5", squad_id="sq1", is_ready=True),
            PlayerSubmission(player_id="p6", squad_id="sq1", is_ready=True),
            PlayerSubmission(player_id="p7", action_text="Соло", secret_intent="Тайна соло", is_ready=True),
            PlayerSubmission(player_id="p8", action_text="Должно игнорироваться", secret_intent="Тайна АФК", is_ready=True),
        ],
    )

    rolls = roll_turn_dice(state, rng=random.Random(123))

    # Only 1 squad roll + 1 solo roll (AFK player p8 gets NO public or secret roll!)
    assert len(rolls.public_rolls) == 2
    sq_roll = next(r for r in rolls.public_rolls if r.kind == "squad")
    solo_roll = next(r for r in rolls.public_rolls if r.kind == "solo")

    # Squad: 5 helpers * +3 = +15 (NO +10 cap!), 2 secrets (including creator) * -3 = -6, state = -25 => total = -16
    assert sq_roll.modifiers.help == 15
    assert sq_roll.modifiers.secret == -6
    assert sq_roll.modifiers.state == -25
    assert sq_roll.modifier_total == -16

    # Solo p7: secret = -10
    assert solo_roll.modifiers.secret == -10
    assert solo_roll.modifier_total == -10

    # Secret rolls: p1, p2, p7 (NOT p8 who is AFK!)
    assert set(rolls.secret_rolls.keys()) == {"p1", "p2", "p7"}
    assert "p8" not in rolls.secret_rolls
    assert all(r.modifiers.secret == 0 and r.is_public is False for r in rolls.secret_rolls.values())

    # Defense rolls cover all active players (including AFK p8)
    assert "p8" in rolls.defense_rolls


def test_no_defense_rolls_when_pvp_disabled() -> None:
    state = GameState(
        room_code="NOPVP1",
        pvp_enabled=False,
        locations=[Location(id="loc_a", name="Квартира")],
        players=[
            Player(id="p1", token="t1", name="Аня", location_id="loc_a"),
            Player(id="p2", token="t2", name="Боря", location_id="loc_a"),
        ],
        submissions=[
            PlayerSubmission(player_id="p1", action_text="Отдыхаю", is_ready=True),
            PlayerSubmission(player_id="p2", action_text="Жду", is_ready=True),
        ],
    )
    rolls = roll_turn_dice(state, rng=random.Random(1))
    assert rolls.defense_rolls == {}
    assert len(rolls.public_rolls) == 2


def test_defense_rolls_only_when_two_active_players_share_location() -> None:
    # Solo player -> no defense_rolls even with pvp_enabled=True
    solo = GameState(
        room_code="SOLO01",
        pvp_enabled=True,
        locations=[Location(id="loc_a", name="Квартира")],
        players=[Player(id="p1", token="t1", name="Аня", location_id="loc_a")],
        submissions=[PlayerSubmission(player_id="p1", action_text="Отдыхаю", is_ready=True)],
    )
    assert roll_turn_dice(solo, rng=random.Random(1)).defense_rolls == {}

    # Players in different locations -> no defense_rolls
    split = GameState(
        room_code="SPLIT1",
        pvp_enabled=True,
        locations=[Location(id="loc_a", name="А"), Location(id="loc_b", name="Б")],
        players=[
            Player(id="p1", token="t1", name="Аня", location_id="loc_a"),
            Player(id="p2", token="t2", name="Боря", location_id="loc_b"),
        ],
        submissions=[
            PlayerSubmission(player_id="p1", action_text="Ищу", is_ready=True),
            PlayerSubmission(player_id="p2", action_text="Ищу", is_ready=True),
        ],
    )
    assert roll_turn_dice(split, rng=random.Random(2)).defense_rolls == {}

    # Two in loc_a, one alone in loc_b -> defense_rolls ONLY for loc_a players
    mixed = GameState(
        room_code="MIXED1",
        pvp_enabled=True,
        locations=[Location(id="loc_a", name="А"), Location(id="loc_b", name="Б")],
        players=[
            Player(id="p1", token="t1", name="Аня", location_id="loc_a"),
            Player(id="p2", token="t2", name="Боря", location_id="loc_a"),
            Player(id="p3", token="t3", name="Вера", location_id="loc_b"),
        ],
        submissions=[
            PlayerSubmission(player_id="p1", action_text="Ищу", is_ready=True),
            PlayerSubmission(player_id="p2", action_text="Ищу", is_ready=True),
            PlayerSubmission(player_id="p3", action_text="Ищу", is_ready=True),
        ],
    )
    mixed_rolls = roll_turn_dice(mixed, rng=random.Random(3))
    assert set(mixed_rolls.defense_rolls.keys()) == {"p1", "p2"}


def test_empty_solo_submission_treated_as_idle_no_rolls() -> None:
    state = GameState(
        room_code="IDLE01",
        pvp_enabled=False,
        locations=[Location(id="loc_a", name="Квартира")],
        players=[
            Player(id="p1", token="t1", name="Активный", location_id="loc_a"),
            Player(id="p2", token="t2", name="ПустаяЗаявка", location_id="loc_a"),
            Player(id="p3", token="t3", name="БезЗаявки", location_id="loc_a"),
        ],
        submissions=[
            PlayerSubmission(player_id="p1", action_text="Чищу фильтр", is_ready=True),
            PlayerSubmission(player_id="p2", action_text="   ", secret_intent="Тайна без действия", is_ready=False),
        ],
    )
    rolls = roll_turn_dice(state, rng=random.Random(7))
    assert [r.player_id for r in rolls.public_rolls] == ["p1"]
    assert rolls.secret_rolls == {}
