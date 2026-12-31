from __future__ import annotations

import random
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from backend.config import PROMPTS_DIR, get_settings
from backend.decay import advance_time_and_decay
from backend.dice import is_player_idle, roll_turn_dice
from backend.events import maybe_pick_random_event, pick_complication_hints
from backend.llm_client import LLMCallResult, StructuredLLMClient
from backend.models import (
    ArbiterOutput,
    DecayResult,
    EpilogueOutput,
    FactItem,
    GameState,
    NarratorOutput,
    PatchReport,
    RandomEventDirective,
    RollResult,
    TurnRolls,
)
from backend.patcher import (
    all_players_dead,
    apply_arbiter_output,
    apply_pre_arbiter_tick,
)

DEFAULT_SQUAD_HELP_TEXT = "Помогаю отряду с общей целью"
HISTORY_LIMIT = 15


def load_prompt(filename: str, prompts_dir: Path | None = None) -> str:
    base = prompts_dir or PROMPTS_DIR
    return (base / filename).read_text(encoding="utf-8")


def resource_level_code(amount: int) -> str:
    """Round exact resource counts into coarse enum codes."""
    if amount <= 0:
        return "empty"
    if amount <= 3:
        return "critical"
    if amount <= 8:
        return "low"
    if amount <= 18:
        return "enough"
    return "abundant"


def resource_level_label(amount: int) -> str:
    """Round exact resource counts into coarse Russian labels."""
    return {
        "empty": "Нет",
        "critical": "Критично",
        "low": "Мало",
        "enough": "Хватает",
        "abundant": "В избытке",
    }[resource_level_code(amount)]


def _strip_player_tokens(players_dump: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{k: v for k, v in p.items() if k != "token"} for p in players_dump]


def _compress_locations(
    locations_dump: list[dict[str, Any]],
    living_location_ids: set[str],
) -> list[dict[str, Any]]:
    """Compress non-base locations without living players to minimal stubs."""
    compact: list[dict[str, Any]] = []
    for loc in locations_dump:
        if not loc.get("is_base") and loc.get("id") not in living_location_ids:
            compact.append(
                {
                    "id": loc["id"],
                    "name": loc["name"],
                    "type": loc["type"],
                    "distance_note": loc.get("distance_note", ""),
                }
            )
        else:
            compact.append(loc)
    return compact


def build_arbiter_payload(
    *,
    state: GameState,
    step_hours: int,
    rolls: TurnRolls,
    decay_result: DecayResult,
    random_event: RandomEventDirective | None,
    pre_warnings: list[str],
    pre_consumed: list[str] | None = None,
    complication_hints: list[str] | None = None,
) -> dict[str, Any]:
    """Build Arbiter input with compressed inactive locations and capped history."""
    state_dump = state.model_dump(
        exclude={
            "pending_rolls",
            "last_public_rolls",
            "last_secret_rolls",
            "last_narrative",
            "previous_summary",
            "last_player_notes",
            "last_player_deltas",
            "last_random_event_tone",
            "last_infra_changes",
            "log_filename",
            "submissions",
            "squads",
        }
    )
    state_dump["players"] = _strip_player_tokens(state_dump["players"])
    living_loc_ids = {p.location_id for p in state.players if p.status != "dead"}
    state_dump["locations"] = _compress_locations(state_dump["locations"], living_loc_ids)
    state_dump["chronicle_archive"] = state_dump["chronicle_archive"][-HISTORY_LIMIT:]
    state_dump["secret_log"] = state_dump["secret_log"][-HISTORY_LIMIT:]

    subs_by_pid = {s.player_id: s for s in state.submissions}
    valid_squad_ids = {sq.id for sq in state.squads}
    prepared_subs: list[dict[str, Any]] = []
    for player in state.players:
        if player.status != "active":
            continue
        sub = subs_by_pid.get(player.id)
        idle = is_player_idle(player, sub, valid_squad_ids)
        if sub is not None:
            sub_dump = sub.model_dump()
        else:
            sub_dump = {
                "player_id": player.id,
                "squad_id": None,
                "action_text": "",
                "secret_intent": "",
                "is_ready": False,
            }
        sub_dump["is_afk"] = bool(player.is_afk)
        sub_dump["is_idle"] = idle
        if (
            sub_dump["squad_id"]
            and sub_dump["squad_id"] in valid_squad_ids
            and not sub_dump["action_text"].strip()
            and not idle
        ):
            sub_dump["action_text"] = DEFAULT_SQUAD_HELP_TEXT
        prepared_subs.append(sub_dump)

    return {
        "turn_context": {
            "turn": state.turn,
            "step_hours": step_hours,
            "elapsed_hours": state.elapsed_hours,
            "current_datetime": state.current_datetime,
            "display_date": state.display_date,
            "time_of_day": state.time_of_day,
            "season": state.season,
            "weather": state.weather,
            "temperature_c": state.temperature_c,
            "pvp_enabled": state.pvp_enabled,
            "is_long_turn": step_hours >= 168,
            "pre_tick_consumed": list(pre_consumed or []),
            "pre_tick_warnings": pre_warnings,
            "complication_hints": list(complication_hints or []),
        },
        "game_state": state_dump,
        "immediate_world_events": list(decay_result.immediate_world_events),
        "random_event_directive": (
            random_event.model_dump() if random_event is not None else None
        ),
        "current_turn_rolls": {
            "public_rolls": [r.model_dump() for r in rolls.public_rolls],
            "secret_rolls": {k: v.model_dump() for k, v in rolls.secret_rolls.items()},
            "defense_rolls": {k: v.model_dump() for k, v in rolls.defense_rolls.items()},
        },
        "untrusted_player_submissions": {
            "squads": [sq.model_dump() for sq in state.squads],
            "submissions": prepared_subs,
        },
    }


def build_narrator_payload(
    *,
    state: GameState,
    step_hours: int,
    decay_result: DecayResult,
    public_facts: list[FactItem],
    next_turn_hook_idea: str,
    previous_summary: str = "",
) -> dict[str, Any]:
    """Build strictly isolated Narrator payload.

    Does NOT pass chronicle_public_entry, secret_log, secret_intent, private facts,
    player notes, tokens, reasoning_brief, or background infrastructure diffs.
    """
    safe_public_facts = [
        {"text": fact.text}
        for fact in public_facts
        if fact.visibility == "public"
    ]

    players_public = [
        {
            "id": p.id,
            "name": p.name,
            "gender": p.gender,
            "status": p.status,
            "is_afk": p.is_afk,
            "location_id": p.location_id,
            "hp": p.hp,
            "stress": p.stress,
            "injuries": [inj.name for inj in p.injuries],
        }
        for p in state.players
    ]

    return {
        "turn_context": {
            "turn": state.turn,
            "step_hours": step_hours,
            "display_date": state.display_date,
            "time_of_day": state.time_of_day,
            "season": state.season,
            "region": state.region,
            "weather": state.weather,
            "temperature_c": state.temperature_c,
        },
        "players_public": players_public,
        "immediate_world_events": list(decay_result.immediate_world_events),
        "public_facts": safe_public_facts,
        "next_turn_hook_idea": next_turn_hook_idea,
        "previous_summary": previous_summary,
    }


def build_epilogue_payload(state: GameState) -> dict[str, Any]:
    """Build Epilogue input without player tokens."""
    state_dump = state.model_dump(
        exclude={
            "submissions",
            "squads",
            "pending_rolls",
            "last_public_rolls",
            "last_secret_rolls",
            "last_player_notes",
            "last_player_deltas",
            "last_random_event_tone",
            "last_infra_changes",
            "log_filename",
        }
    )
    state_dump["players"] = _strip_player_tokens(state_dump["players"])
    return {
        "game_summary": {
            "room_code": state.room_code,
            "turns_played": state.turn,
            "elapsed_hours": state.elapsed_hours,
            "target_hours": state.target_hours,
            "sandbox_mode": state.sandbox_mode,
            "epilogue_reason": state.epilogue_reason,
            "current_datetime": state.current_datetime,
            "display_date": state.display_date,
            "season": state.season,
            "region": state.region,
            "weather": state.weather,
            "temperature_c": state.temperature_c,
        },
        "world_state": state_dump,
    }


class TurnExecutionResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    state: GameState
    rolls: TurnRolls
    decay_result: DecayResult
    random_event: RandomEventDirective | None = None
    complication_hints: list[str] = Field(default_factory=list)
    pre_consumed: list[str] = Field(default_factory=list)
    pre_warnings: list[str] = Field(default_factory=list)
    patch_report: PatchReport
    arbiter_result: LLMCallResult[ArbiterOutput]
    narrator_result: LLMCallResult[NarratorOutput]
    arbiter_payload: dict[str, Any]
    narrator_payload: dict[str, Any]


async def run_turn(
    state: GameState,
    step_hours: int,
    llm_client: StructuredLLMClient,
    *,
    rng: random.Random | None = None,
    update_weather: bool = True,
    existing_rolls: TurnRolls | None = None,
    previous_summary: str | None = None,
    on_rolls_ready: Callable[[GameState, TurnRolls], Awaitable[None]] | None = None,
) -> TurnExecutionResult:
    """Execute one full turn: Decay -> Pre-Tick -> Dice -> Arbiter -> Patcher -> Narrator."""
    working = state.model_copy(deep=True)
    prior_summary = (
        previous_summary
        if previous_summary is not None
        else (working.last_narrative.public_summary if working.last_narrative else working.previous_summary)
    )
    working.turn += 1
    working.current_step_hours = step_hours
    working.phase = "RESOLVING"

    decay_result = advance_time_and_decay(
        working,
        step_hours,
        rng=rng,
        update_weather=update_weather,
    )
    working.last_infra_changes = list(decay_result.infra_changes)

    pre_healed: dict[str, list[str]] = {}
    pre_consumed: list[str] = []
    pre_warnings = apply_pre_arbiter_tick(
        working,
        step_hours,
        healed_out=pre_healed,
        consumed_out=pre_consumed,
    )

    rolls = existing_rolls if existing_rolls is not None else roll_turn_dice(working, rng=rng)
    working.pending_rolls = rolls
    working.last_public_rolls = list(rolls.public_rolls)
    working.last_secret_rolls = dict(rolls.secret_rolls)
    if on_rolls_ready is not None:
        await on_rolls_ready(working.model_copy(deep=True), rolls)

    random_event = maybe_pick_random_event(working, rng=rng)
    working.last_random_event_tone = random_event.tone if random_event is not None else None
    if random_event is not None:
        working.last_event_id = random_event.id

    comp_ids, comp_hints = pick_complication_hints(working, rolls, rng=rng)
    working.last_complication_ids = comp_ids

    arbiter_payload = build_arbiter_payload(
        state=working,
        step_hours=step_hours,
        rolls=rolls,
        decay_result=decay_result,
        random_event=random_event,
        pre_warnings=pre_warnings,
        pre_consumed=pre_consumed,
        complication_hints=comp_hints,
    )
    arbiter_result = await llm_client.generate_structured(
        system_prompt=load_prompt("arbiter.txt"),
        user_payload=arbiter_payload,
        output_model=ArbiterOutput,
        schema_name="arbiter_output",
    )

    patch_report = apply_arbiter_output(
        working,
        arbiter_result.parsed,
        step_hours,
        pre_healed_injuries=pre_healed,
    )
    working.pending_rolls = None
    working.last_public_rolls = list(rolls.public_rolls)
    working.last_secret_rolls = dict(rolls.secret_rolls)

    narrator_payload = build_narrator_payload(
        state=working,
        step_hours=step_hours,
        decay_result=decay_result,
        public_facts=patch_report.public_facts,
        next_turn_hook_idea=arbiter_result.parsed.next_turn_hook_idea,
        previous_summary=prior_summary,
    )
    narrator_result = await llm_client.generate_structured(
        system_prompt=load_prompt("narrator.txt"),
        user_payload=narrator_payload,
        output_model=NarratorOutput,
        schema_name="narrator_output",
    )

    working.last_narrative = narrator_result.parsed
    working.previous_summary = prior_summary
    if all_players_dead(working):
        working.phase = "EPILOGUE"
        working.epilogue_reason = "all_dead"
        working.can_continue_sandbox = False
    elif not working.sandbox_mode and working.elapsed_hours >= working.target_hours:
        working.phase = "EPILOGUE"
        working.epilogue_reason = "goal_reached"
        working.can_continue_sandbox = True
    else:
        working.phase = "REVIEW"
        working.epilogue_reason = None
        working.can_continue_sandbox = False

    return TurnExecutionResult(
        state=working,
        rolls=rolls,
        decay_result=decay_result,
        random_event=random_event,
        complication_hints=comp_hints,
        pre_consumed=pre_consumed,
        pre_warnings=pre_warnings,
        patch_report=patch_report,
        arbiter_result=arbiter_result,
        narrator_result=narrator_result,
        arbiter_payload=arbiter_payload,
        narrator_payload=narrator_payload,
    )


async def run_epilogue(
    state: GameState,
    llm_client: StructuredLLMClient,
) -> tuple[GameState, LLMCallResult[EpilogueOutput]]:
    """Generate structured Epilogue and move state to EPILOGUE phase."""
    working = state.model_copy(deep=True)
    settings = get_settings()
    epilogue_payload = build_epilogue_payload(working)
    result = await llm_client.generate_structured(
        system_prompt=load_prompt("epilogue.txt"),
        user_payload=epilogue_payload,
        output_model=EpilogueOutput,
        schema_name="epilogue_output",
        model_override=settings.openrouter_epilogue_model,
    )
    working.phase = "EPILOGUE"
    return working, result
