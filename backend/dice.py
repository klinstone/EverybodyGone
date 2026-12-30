from __future__ import annotations

import random

from backend.models import (
    Difficulty,
    GameState,
    Player,
    PlayerSubmission,
    RollBand,
    RollModifiers,
    RollResult,
    TurnRolls,
)

MODE_MODIFIERS: dict[Difficulty, int] = {
    "easy": 15,
    "realistic": 0,
    "hardcore": -15,
}

MIN_MODIFIER = -40
MAX_MODIFIER = 40


def clamp(value: int, low: int, high: int) -> int:
    return max(low, min(high, value))


def classify_roll(natural_roll: int, effective_roll: int) -> RollBand:
    """Classify d100 outcome; crits depend STRICTLY on natural_roll (1-2 / 99-100)."""
    if natural_roll <= 2:
        return "critical_fail"
    if natural_roll >= 99:
        return "critical_success"
    if effective_roll <= 25:
        return "fail"
    if effective_roll <= 45:
        return "fail_with_silver_lining"
    if effective_roll <= 70:
        return "success_with_cost"
    return "success"


def compute_state_modifier(player: Player) -> int:
    """Compute M_state: -15 for any major/critical injury, -10 for stress >= 70."""
    mod = 0
    if any(inj.severity in ("major", "critical") for inj in player.injuries):
        mod -= 15
    if player.stress >= 70:
        mod -= 10
    return mod


def roll_single_d100(
    *,
    roll_id: str,
    kind: str,
    natural_roll: int,
    modifiers: RollModifiers,
    is_public: bool,
    squad_id: str | None = None,
    player_id: str | None = None,
    participant_ids: list[str] | None = None,
    label: str = "",
) -> RollResult:
    raw_total = (
        modifiers.mode
        + modifiers.help
        + modifiers.state
        + modifiers.secret
        + modifiers.dog
    )
    modifier_total = clamp(raw_total, MIN_MODIFIER, MAX_MODIFIER)
    effective_roll = clamp(natural_roll + modifier_total, 1, 100)
    return RollResult(
        roll_id=roll_id,
        kind=kind,  # type: ignore[arg-type]
        squad_id=squad_id,
        player_id=player_id,
        participant_ids=list(participant_ids or []),
        natural_roll=natural_roll,
        modifiers=modifiers,
        modifier_total=modifier_total,
        effective_roll=effective_roll,
        roll_band=classify_roll(natural_roll, effective_roll),
        is_public=is_public,
        label=label,
    )


def _collect_dog_buff_targets(
    players_by_id: dict[str, Player],
    subs_by_player: dict[str, PlayerSubmission],
) -> set[str]:
    """Return active human player IDs buffed by an active dog in the SAME location."""
    buffed: set[str] = set()
    for player in players_by_id.values():
        if player.entity_type != "dog" or player.status != "active":
            continue
        sub = subs_by_player.get(player.id)
        if not sub or sub.dog_sense_mode != "buff" or not sub.dog_sense_target_id:
            continue
        target = players_by_id.get(sub.dog_sense_target_id)
        if (
            target is not None
            and target.entity_type == "human"
            and target.status == "active"
            and target.location_id == player.location_id
        ):
            buffed.add(target.id)
    return buffed


def roll_turn_dice(
    state: GameState,
    rng: random.Random | None = None,
) -> TurnRolls:
    """Roll all d100 dice for the current turn. Dogs NEVER roll."""
    generator = rng or random.Random()
    players_by_id = {p.id: p for p in state.players}
    subs_by_player = {s.player_id: s for s in state.submissions}
    active_humans = [
        p for p in state.players if p.entity_type == "human" and p.status == "active"
    ]
    mode_mod = MODE_MODIFIERS[state.difficulty]
    buffed_ids = _collect_dog_buff_targets(players_by_id, subs_by_player)

    valid_squads = {sq.id: sq for sq in state.squads}
    squad_members: dict[str, list[Player]] = {sq.id: [] for sq in state.squads}
    solo_players: list[Player] = []

    for player in active_humans:
        sub = subs_by_player.get(player.id)
        if sub and sub.squad_id and sub.squad_id in valid_squads:
            squad_members[sub.squad_id].append(player)
        else:
            solo_players.append(player)

    public_rolls: list[RollResult] = []
    secret_rolls: dict[str, RollResult] = {}
    defense_rolls: dict[str, RollResult] = {}

    # 1. One shared roll per active squad (uses leader state + help bonus)
    for squad in state.squads:
        members = squad_members[squad.id]
        if not members:
            continue
        leader = next(
            (m for m in members if m.id == squad.creator_player_id),
            members[0],
        )
        leader_sub = subs_by_player.get(leader.id)
        leader_has_secret = bool(leader_sub and leader_sub.secret_intent.strip())
        help_mod = min(10, 5 * (len(members) - 1))
        dog_mod = 10 if any(m.id in buffed_ids for m in members) else 0
        modifiers = RollModifiers(
            mode=mode_mod,
            help=help_mod,
            state=compute_state_modifier(leader),
            secret=-10 if leader_has_secret else 0,
            dog=dog_mod,
        )
        public_rolls.append(
            roll_single_d100(
                roll_id=f"roll_sq_{squad.id}",
                kind="squad",
                squad_id=squad.id,
                player_id=leader.id,
                participant_ids=[m.id for m in members],
                natural_roll=generator.randint(1, 100),
                modifiers=modifiers,
                is_public=True,
                label=f"Отряд: {squad.goal_text}",
            )
        )

    # 2. One roll per solo active human
    for player in solo_players:
        sub = subs_by_player.get(player.id)
        has_secret = bool(sub and sub.secret_intent.strip())
        modifiers = RollModifiers(
            mode=mode_mod,
            help=0,
            state=compute_state_modifier(player),
            secret=-10 if has_secret else 0,
            dog=10 if player.id in buffed_ids else 0,
        )
        public_rolls.append(
            roll_single_d100(
                roll_id=f"roll_solo_{player.id}",
                kind="solo",
                player_id=player.id,
                participant_ids=[player.id],
                natural_roll=generator.randint(1, 100),
                modifiers=modifiers,
                is_public=True,
                label=f"Соло: {player.name}",
            )
        )

    # 3. Private secret_intent roll for each active human with non-empty secret_intent
    for player in active_humans:
        sub = subs_by_player.get(player.id)
        if not sub or not sub.secret_intent.strip():
            continue
        modifiers = RollModifiers(
            mode=mode_mod,
            help=0,
            state=compute_state_modifier(player),
            secret=0,
            dog=0,
        )
        secret_rolls[player.id] = roll_single_d100(
            roll_id=f"roll_secret_{player.id}",
            kind="secret",
            player_id=player.id,
            participant_ids=[player.id],
            natural_roll=generator.randint(1, 100),
            modifiers=modifiers,
            is_public=False,
            label=f"Секретное действие: {player.name}",
        )

    # 4. Hidden defense_roll per active human when PvP is enabled
    if state.pvp_enabled:
        for player in active_humans:
            modifiers = RollModifiers(
                mode=mode_mod,
                help=0,
                state=compute_state_modifier(player),
                secret=0,
                dog=0,
            )
            defense_rolls[player.id] = roll_single_d100(
                roll_id=f"roll_def_{player.id}",
                kind="defense",
                player_id=player.id,
                participant_ids=[player.id],
                natural_roll=generator.randint(1, 100),
                modifiers=modifiers,
                is_public=False,
                label=f"Защита (PvP): {player.name}",
            )

    return TurnRolls(
        public_rolls=public_rolls,
        secret_rolls=secret_rolls,
        defense_rolls=defense_rolls,
    )
