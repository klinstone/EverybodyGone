from __future__ import annotations

from typing import Any

from backend.models import EpilogueOutput, GameState, Location, Player, RollResult
from backend.pipeline import resource_level_code


def _public_location(loc: Location) -> dict[str, Any]:
    """Serialize location with coarse enum resource levels."""
    return {
        "id": loc.id,
        "name": loc.name,
        "type": loc.type,
        "is_base": loc.is_base,
        "distance_note": loc.distance_note,
        "heat_source": loc.heat_source,
        "water_source": loc.water_source,
        "power_source": loc.power_source,
        "features": list(loc.features),
        "food_level": resource_level_code(loc.resources.food_rations),
        "water_level": resource_level_code(loc.resources.water_rations),
        "meds_level": resource_level_code(loc.resources.meds),
        "stash": list(loc.stash),
        "notes": loc.notes,
    }


def _public_player(player: Player) -> dict[str, Any]:
    """Serialize player publicly (no token)."""
    return {
        "id": player.id,
        "is_bot": player.is_bot,
        "name": player.name,
        "age": player.age,
        "gender": player.gender,
        "status": player.status,
        "is_afk": player.is_afk,
        "location_id": player.location_id,
        "hp": player.hp,
        "stress": player.stress,
        "injuries": [inj.model_dump() for inj in player.injuries],
        "skills": player.skills.model_dump(),
        "carried": list(player.carried),
    }


def host_public_roll(roll: RollResult) -> dict[str, Any]:
    """Sanitized public roll for /host: hides natural_roll and modifiers to protect secrets."""
    return {
        "label": roll.label,
        "kind": roll.kind,
        "participant_ids": list(roll.participant_ids),
        "effective_roll": roll.effective_roll,
        "roll_band": roll.roll_band,
        "is_crit": roll.roll_band in ("critical_fail", "critical_success"),
    }


def _public_readiness(state: GameState) -> list[dict[str, Any]]:
    """Expose readiness and action_text ONLY for players with is_ready == True (never secret_intent)."""
    subs = {s.player_id: s for s in state.submissions}
    result: list[dict[str, Any]] = []
    for p in state.players:
        sub = subs.get(p.id)
        is_ready = bool(sub.is_ready) if sub else False
        result.append(
            {
                "player_id": p.id,
                "squad_id": sub.squad_id if sub else None,
                "is_ready": is_ready,
                "action_text": sub.action_text if (sub and is_ready) else None,
            }
        )
    return result


def _host_epilogue(epilogue: EpilogueOutput | None, phase: str) -> dict[str, Any] | None:
    if epilogue is None or phase != "EPILOGUE":
        return None
    # Keep secrets_revealed gated behind «Показать все тайны» endpoint
    return {
        "title": epilogue.title,
        "group_fate": epilogue.group_fate,
        "player_fates": [pf.model_dump() for pf in epilogue.player_fates],
    }


def _shared_public_world(
    state: GameState,
    epilogue: EpilogueOutput | None = None,
) -> dict[str, Any]:
    planning_turn = state.turn + 1 if state.phase == "PLANNING" else state.turn
    return {
        "room_code": state.room_code,
        "turn": state.turn,
        "planning_turn": planning_turn,
        "target_years": state.target_years,
        "target_months": state.target_months,
        "target_days": state.target_days,
        "target_hours": state.target_hours,
        "sandbox_mode": state.sandbox_mode,
        "epilogue_reason": state.epilogue_reason,
        "can_continue_sandbox": state.can_continue_sandbox,
        "turn_version": state.turn_version,
        "phase": state.phase,
        "pvp_enabled": state.pvp_enabled,
        "has_pending_rolls": state.pending_rolls is not None,
        "prologue_text": state.prologue_text if planning_turn <= 1 else "",
        "start_datetime": state.start_datetime,
        "current_datetime": state.current_datetime,
        "elapsed_hours": state.elapsed_hours,
        "current_step_hours": state.current_step_hours,
        "display_date": state.display_date,
        "time_of_day": state.time_of_day,
        "season": state.season,
        "region": state.region,
        "weather": state.weather,
        "temperature_c": state.temperature_c,
        "infrastructure": state.infrastructure.model_dump(),
        "knowledge_archives": list(state.knowledge_archives),
        "locations": [_public_location(loc) for loc in state.locations],
        "vehicles": [veh.model_dump() for veh in state.vehicles],
        "players": [_public_player(p) for p in state.players],
        "active_threats": [t.model_dump() for t in state.active_threats],
        "squads": [sq.model_dump() for sq in state.squads],
        "readiness": _public_readiness(state),
        "last_public_rolls": [
            host_public_roll(r)
            for r in state.last_public_rolls
            if r.is_public and r.kind in ("squad", "solo")
        ],
        "last_narrative": state.last_narrative.model_dump() if state.last_narrative else None,
        "last_random_event_tone": state.last_random_event_tone,
        "last_infra_changes": [c.model_dump() for c in state.last_infra_changes],
        "epilogue": _host_epilogue(epilogue, state.phase),
        "canon_facts": list(state.canon_facts),
        "chronicle_recent": list(state.chronicle_recent),
        "chronicle_archive": list(state.chronicle_archive),
    }


def host_projection(
    state: GameState,
    epilogue: EpilogueOutput | None = None,
) -> dict[str, Any]:
    """Shared TV (/host) projection.

    Strictly omits: player.token, secret_log, secrets_revealed, secret_intent,
    last_secret_rolls, last_player_notes, natural_roll/modifiers,
    unready action drafts, and raw resource counts.
    """
    payload = _shared_public_world(state, epilogue=epilogue)
    payload["role_view"] = "host"
    return payload


def player_projection(
    state: GameState,
    player_id: str,
    epilogue: EpilogueOutput | None = None,
) -> dict[str, Any]:
    """Mobile (/play) projection for one authenticated player."""
    player = next((p for p in state.players if p.id == player_id), None)
    if player is None:
        raise KeyError(f"Player '{player_id}' not found")

    sub = next((s for s in state.submissions if s.player_id == player_id), None)
    my_public_roll = next(
        (
            r.model_dump()
            for r in state.last_public_rolls
            if r.is_public and player_id in r.participant_ids
        ),
        None,
    )
    my_secret_roll = state.last_secret_rolls.get(player_id)
    my_turn_delta = state.last_player_deltas.get(player_id)

    me_data = _public_player(player)

    payload = _shared_public_world(state, epilogue=epilogue)
    payload["role_view"] = "player"
    payload["me"] = me_data
    payload["my_submission"] = (
        sub.model_dump()
        if sub is not None
        else {
            "player_id": player.id,
            "squad_id": None,
            "action_text": "",
            "secret_intent": "",
            "is_ready": False,
        }
    )
    payload["my_public_roll"] = my_public_roll
    payload["my_secret_roll"] = my_secret_roll.model_dump() if my_secret_roll else None
    payload["my_private_note"] = state.last_player_notes.get(player_id)
    payload["my_turn_delta"] = my_turn_delta.model_dump() if my_turn_delta else None
    return payload


def admin_projection(
    state: GameState,
    turns: list[dict[str, Any]],
    epilogue: EpilogueOutput | None = None,
) -> dict[str, Any]:
    """Full raw debug projection for /admin123 (exact resources, tokens, secret_log, turns)."""
    return {
        "role_view": "admin",
        "state": state.model_dump(),
        "epilogue": epilogue.model_dump() if epilogue else None,
        "turns": turns,
    }
