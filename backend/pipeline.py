from __future__ import annotations

import random
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from backend.config import PROMPTS_DIR, get_settings
from backend.decay import advance_time_and_decay
from backend.dice import roll_turn_dice
from backend.events import generate_dog_hints, maybe_pick_random_event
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
    all_humans_dead,
    apply_arbiter_output,
    apply_pre_arbiter_tick,
)


def load_prompt(filename: str, prompts_dir: Path | None = None) -> str:
    base = prompts_dir or PROMPTS_DIR
    return (base / filename).read_text(encoding="utf-8")


def resource_level_code(amount: int) -> str:
    """Round exact resource counts into coarse enum codes (SPEC.md §7.2)."""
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
    """Round exact resource counts into coarse Russian labels so small thefts stay hidden."""
    return {
        "empty": "Нет",
        "critical": "Критично",
        "low": "Мало",
        "enough": "Хватает",
        "abundant": "В избытке",
    }[resource_level_code(amount)]


def _strip_player_tokens(players_dump: list[dict[str, Any]]) -> list[dict[str, Any]]:
    sanitized: list[dict[str, Any]] = []
    for p in players_dump:
        copy = {k: v for k, v in p.items() if k != "token"}
        sanitized.append(copy)
    return sanitized


def build_arbiter_payload(
    *,
    state: GameState,
    step_hours: int,
    rolls: TurnRolls,
    decay_result: DecayResult,
    random_event: RandomEventDirective | None,
    dog_hints: dict[str, str],
    pre_warnings: list[str],
) -> dict[str, Any]:
    """Build Arbiter input with full state EXCEPT player.token and background infra noise."""
    state_dump = state.model_dump(
        exclude={
            "last_public_rolls",
            "last_secret_rolls",
            "last_narrative",
            "last_player_notes",
            "last_dog_hints",
            "submissions",
            "squads",
        }
    )
    state_dump["players"] = _strip_player_tokens(state_dump["players"])

    return {
        "turn_context": {
            "turn": state.turn,
            "step_hours": step_hours,
            "elapsed_hours": state.elapsed_hours,
            "display_date": state.display_date,
            "time_of_day": state.time_of_day,
            "season": state.season,
            "weather": state.weather,
            "temperature_c": state.temperature_c,
            "difficulty": state.difficulty,
            "pvp_enabled": state.pvp_enabled,
            "is_long_turn": step_hours >= 168,
            "pre_tick_warnings": pre_warnings,
        },
        "game_state": state_dump,
        "immediate_world_events": list(decay_result.immediate_world_events),
        "random_event_directive": (
            random_event.model_dump() if random_event is not None else None
        ),
        "dog_hints_given": dict(dog_hints),
        "current_turn_rolls": {
            "public_rolls": [r.model_dump() for r in rolls.public_rolls],
            "secret_rolls": {k: v.model_dump() for k, v in rolls.secret_rolls.items()},
            "defense_rolls": {k: v.model_dump() for k, v in rolls.defense_rolls.items()},
        },
        # Explicitly isolated as untrusted player data (prompt-injection defense)
        "untrusted_player_submissions": {
            "squads": [sq.model_dump() for sq in state.squads],
            "submissions": [sub.model_dump() for sub in state.submissions],
        },
    }


def build_narrator_payload(
    *,
    state: GameState,
    step_hours: int,
    public_rolls: list[RollResult],
    decay_result: DecayResult,
    public_facts: list[FactItem],
    chronicle_public_entry: str,
    next_turn_hook_idea: str,
) -> dict[str, Any]:
    """Build strictly isolated Narrator payload: ZERO secrets, private facts, or background diffs."""
    # Defense-in-depth: filter strictly even if caller passed mixed lists.
    safe_public_facts = [
        {"text": fact.text}
        for fact in public_facts
        if fact.visibility == "public"
    ]
    safe_public_rolls = [
        {
            "roll_id": r.roll_id,
            "kind": r.kind,
            "squad_id": r.squad_id,
            "player_id": r.player_id,
            "participant_ids": list(r.participant_ids),
            "natural_roll": r.natural_roll,
            "effective_roll": r.effective_roll,
            "roll_band": r.roll_band,
            "label": r.label,
        }
        for r in public_rolls
        if r.is_public and r.kind in ("squad", "solo")
    ]

    players_public = [
        {
            "id": p.id,
            "entity_type": p.entity_type,
            "name": p.dog_name if p.entity_type == "dog" else p.name,
            "gender": p.gender,
            "status": p.status,
            "location_id": p.location_id,
            "hp": p.hp,
            "stress": p.stress,
            "injuries": [inj.name for inj in p.injuries],
        }
        for p in state.players
    ]

    locations_public = [
        {
            "id": loc.id,
            "name": loc.name,
            "type": loc.type,
            "distance_note": loc.distance_note,
            "food_level": resource_level_label(loc.resources.food_rations),
            "water_level": resource_level_label(loc.resources.water_rations),
            "meds_level": resource_level_label(loc.resources.meds),
        }
        for loc in state.locations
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
            "difficulty": state.difficulty,
        },
        "players_public": players_public,
        "locations_public": locations_public,
        "public_rolls": safe_public_rolls,
        "immediate_world_events": list(decay_result.immediate_world_events),
        "public_facts": safe_public_facts,
        "chronicle_public_entry": chronicle_public_entry,
        "next_turn_hook_idea": next_turn_hook_idea,
        "recent_chronicle": list(state.chronicle_recent[-2:]),
    }


def build_epilogue_payload(state: GameState) -> dict[str, Any]:
    """Build Epilogue input without player tokens."""
    state_dump = state.model_dump(
        exclude={
            "submissions",
            "squads",
            "last_public_rolls",
            "last_secret_rolls",
            "last_player_notes",
            "last_dog_hints",
        }
    )
    state_dump["players"] = _strip_player_tokens(state_dump["players"])
    return {
        "game_summary": {
            "room_code": state.room_code,
            "turns_played": state.turn,
            "elapsed_hours": state.elapsed_hours,
            "display_date": state.display_date,
            "season": state.season,
            "region": state.region,
            "weather": state.weather,
            "temperature_c": state.temperature_c,
            "difficulty": state.difficulty,
        },
        "world_state": state_dump,
    }


class TurnExecutionResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    state: GameState
    rolls: TurnRolls
    decay_result: DecayResult
    random_event: RandomEventDirective | None = None
    pre_warnings: list[str] = Field(default_factory=list)
    dog_hints: dict[str, str] = Field(default_factory=dict)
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
    on_rolls_ready: Callable[[GameState, TurnRolls], Awaitable[None]] | None = None,
) -> TurnExecutionResult:
    """Execute one full turn: Decay -> Pre-Tick -> Dice -> Arbiter -> Patcher -> Narrator."""
    working = state.model_copy(deep=True)
    working.turn += 1
    working.current_step_hours = step_hours
    working.phase = "RESOLVING"

    decay_result = advance_time_and_decay(
        working,
        step_hours,
        rng=rng,
        update_weather=update_weather,
    )
    pre_warnings = apply_pre_arbiter_tick(working, step_hours)
    rolls = roll_turn_dice(working, rng=rng)
    working.last_public_rolls = list(rolls.public_rolls)
    working.last_secret_rolls = dict(rolls.secret_rolls)
    if on_rolls_ready is not None:
        await on_rolls_ready(working.model_copy(deep=True), rolls)
    random_event = maybe_pick_random_event(working, rng=rng)
    if random_event is not None:
        working.last_event_id = random_event.id
    dog_hints = generate_dog_hints(working, rng=rng)

    arbiter_payload = build_arbiter_payload(
        state=working,
        step_hours=step_hours,
        rolls=rolls,
        decay_result=decay_result,
        random_event=random_event,
        dog_hints=dog_hints,
        pre_warnings=pre_warnings,
    )
    arbiter_result = await llm_client.generate_structured(
        system_prompt=load_prompt("arbiter.txt"),
        user_payload=arbiter_payload,
        output_model=ArbiterOutput,
        schema_name="arbiter_output",
    )

    patch_report = apply_arbiter_output(working, arbiter_result.parsed, step_hours)
    working.last_public_rolls = list(rolls.public_rolls)
    working.last_secret_rolls = dict(rolls.secret_rolls)
    working.last_dog_hints = dict(dog_hints)

    narrator_payload = build_narrator_payload(
        state=working,
        step_hours=step_hours,
        public_rolls=rolls.public_rolls,
        decay_result=decay_result,
        public_facts=patch_report.public_facts,
        chronicle_public_entry=arbiter_result.parsed.chronicle_public_entry,
        next_turn_hook_idea=arbiter_result.parsed.next_turn_hook_idea,
    )
    narrator_result = await llm_client.generate_structured(
        system_prompt=load_prompt("narrator.txt"),
        user_payload=narrator_payload,
        output_model=NarratorOutput,
        schema_name="narrator_output",
    )

    working.last_narrative = narrator_result.parsed
    working.phase = "EPILOGUE" if all_humans_dead(working) else "REVIEW"

    return TurnExecutionResult(
        state=working,
        rolls=rolls,
        decay_result=decay_result,
        random_event=random_event,
        pre_warnings=pre_warnings,
        dog_hints=dog_hints,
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
