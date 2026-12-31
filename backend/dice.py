from __future__ import annotations

import random

from backend.models import (
    GameState,
    Player,
    PlayerSubmission,
    RollBand,
    RollModifiers,
    RollResult,
    TurnRolls,
)

MIN_MODIFIER = -40
MAX_MODIFIER = 40
SQUAD_HELP_BONUS = 3
SQUAD_SECRET_PENALTY = -3
SOLO_SECRET_PENALTY = -10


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


def is_player_idle(
    player: Player,
    submission: PlayerSubmission | None,
    valid_squad_ids: set[str],
) -> bool:
    """Return True if player is AFK or has an empty solo submission (no squad, no action_text)."""
    if player.is_afk:
        return True
    if submission is None:
        return True
    if submission.squad_id and submission.squad_id in valid_squad_ids:
        return False
    return not submission.action_text.strip()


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
    raw_total = modifiers.help + modifiers.state + modifiers.secret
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


def roll_turn_dice(
    state: GameState,
    rng: random.Random | None = None,
) -> TurnRolls:
    """Roll all d100 dice for the current turn.

    Rules:
    - AFK players and players with empty solo submission (e.g. on force_resolve)
      do NOT get public or secret rolls.
    - Squad roll: +3 per member beyond creator (no +10 cap; total clamped [-40, +40]).
    - Secret in squad: -3 per squad member (including creator) with non-empty secret_intent.
    - Secret in solo: -10 to the solo player's main roll.
    - PvP defense_rolls: ONLY when pvp_enabled=True AND a location has >= 2 active players.
    - Crits depend STRICTLY on natural_roll (1-2 / 99-100).
    """
    generator = rng or random.Random()
    subs_by_player = {s.player_id: s for s in state.submissions}
    valid_squads = {sq.id: sq for sq in state.squads}
    valid_squad_ids = set(valid_squads.keys())

    active_players = [p for p in state.players if p.status == "active"]
    acting_players = [
        p
        for p in active_players
        if not is_player_idle(p, subs_by_player.get(p.id), valid_squad_ids)
    ]

    squad_members: dict[str, list[Player]] = {sq.id: [] for sq in state.squads}
    solo_players: list[Player] = []

    for player in acting_players:
        sub = subs_by_player.get(player.id)
        if sub and sub.squad_id and sub.squad_id in valid_squads:
            squad_members[sub.squad_id].append(player)
        else:
            solo_players.append(player)

    public_rolls: list[RollResult] = []
    secret_rolls: dict[str, RollResult] = {}
    defense_rolls: dict[str, RollResult] = {}

    # 1. One shared roll per active squad
    for squad in state.squads:
        members = squad_members[squad.id]
        if not members:
            continue
        leader = next(
            (m for m in members if m.id == squad.creator_player_id),
            members[0],
        )
        helpers_count = max(0, len(members) - 1)
        help_mod = SQUAD_HELP_BONUS * helpers_count
        secret_count = sum(
            1
            for m in members
            if (sub := subs_by_player.get(m.id)) is not None and sub.secret_intent.strip()
        )
        secret_mod = SQUAD_SECRET_PENALTY * secret_count
        modifiers = RollModifiers(
            help=help_mod,
            state=compute_state_modifier(leader),
            secret=secret_mod,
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

    # 2. One roll per active non-idle solo player
    for player in solo_players:
        sub = subs_by_player.get(player.id)
        has_secret = bool(sub and sub.secret_intent.strip())
        modifiers = RollModifiers(
            help=0,
            state=compute_state_modifier(player),
            secret=SOLO_SECRET_PENALTY if has_secret else 0,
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

    # 3. Private secret_intent roll for each acting player with non-empty secret_intent
    for player in acting_players:
        sub = subs_by_player.get(player.id)
        if not sub or not sub.secret_intent.strip():
            continue
        modifiers = RollModifiers(
            help=0,
            state=compute_state_modifier(player),
            secret=0,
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

    # 4. Hidden defense_roll ONLY when pvp_enabled=True AND >= 2 active players share a location
    if state.pvp_enabled:
        counts_by_loc: dict[str, int] = {}
        for player in active_players:
            counts_by_loc[player.location_id] = counts_by_loc.get(player.location_id, 0) + 1
        contested_locs = {lid for lid, cnt in counts_by_loc.items() if cnt >= 2}
        if contested_locs:
            for player in active_players:
                if player.location_id not in contested_locs:
                    continue
                modifiers = RollModifiers(
                    help=0,
                    state=compute_state_modifier(player),
                    secret=0,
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
