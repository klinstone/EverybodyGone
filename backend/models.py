from __future__ import annotations

from copy import deepcopy
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Season = Literal["winter", "spring", "summer", "autumn"]
TimeOfDay = Literal["morning", "day", "evening", "night"]
GamePhase = Literal["LOBBY", "PLANNING", "RESOLVING", "REVIEW", "EPILOGUE"]
Gender = Literal["M", "F"]
PlayerStatus = Literal["active", "incapacitated", "dead"]
EpilogueReason = Literal["goal_reached", "all_dead", "manual"]
SkillName = Literal[
    "driving",
    "medicine",
    "mechanics",
    "electronics",
    "crafting",
    "survival",
]
LocationType = Literal["urban", "suburban", "rural", "wilderness", "transit"]
HeatSource = Literal["central", "stove_wood", "gas_heater", "none"]
WaterSource = Literal["tap", "well", "river", "rain_filter", "none"]
PowerSource = Literal["grid", "generator", "solar", "none"]
FuelType = Literal["gasoline", "diesel", "lpg"]
VehicleCondition = Literal["ok", "damaged", "broken"]
InjurySeverity = Literal["minor", "major", "critical"]
Urgency = Literal["low", "medium", "high"]
RollKind = Literal["squad", "solo", "secret", "defense"]
RollBand = Literal[
    "critical_fail",
    "fail",
    "fail_with_silver_lining",
    "success_with_cost",
    "success",
    "critical_success",
]
EventTone = Literal["positive", "negative", "atmospheric"]


def compute_target_hours(years: int = 0, months: int = 0, days: int = 10) -> int:
    """Compute survival goal duration in hours (minimum 24h)."""
    total = max(0, years) * 365 * 24 + max(0, months) * 30 * 24 + max(0, days) * 24
    return max(24, total)


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---------------------------------------------------------------------------
# Game State models
# ---------------------------------------------------------------------------


class ResourcePool(StrictModel):
    food_rations: int = 0
    water_rations: int = 0
    meds: int = 0


class Vehicle(StrictModel):
    id: str
    name: str
    fuel_type: FuelType
    fuel_pct: int = 50
    condition: VehicleCondition = "ok"
    location_id: str


class Location(StrictModel):
    id: str
    name: str
    type: LocationType = "urban"
    is_base: bool = False
    distance_note: str = "0 км (старт)"
    heat_source: HeatSource = "central"
    water_source: WaterSource = "tap"
    power_source: PowerSource = "grid"
    features: list[str] = Field(default_factory=list)
    resources: ResourcePool = Field(default_factory=ResourcePool)
    stash: list[str] = Field(default_factory=list)
    notes: str = ""


class Injury(StrictModel):
    id: str
    name: str
    severity: InjurySeverity
    hours_remaining: int


class PlayerSkills(StrictModel):
    driving: int = Field(default=0, ge=0, le=3)
    medicine: int = Field(default=0, ge=0, le=3)
    mechanics: int = Field(default=0, ge=0, le=3)
    electronics: int = Field(default=0, ge=0, le=3)
    crafting: int = Field(default=0, ge=0, le=3)
    survival: int = Field(default=0, ge=0, le=3)


class Player(StrictModel):
    id: str
    token: str
    is_bot: bool = False
    name: str
    age: int | None = None
    gender: Gender | None = None
    status: PlayerStatus = "active"
    is_afk: bool = False
    location_id: str
    hp: int = 100
    stress: int = 35
    injuries: list[Injury] = Field(default_factory=list)
    skills: PlayerSkills = Field(default_factory=PlayerSkills)
    carried: list[str] = Field(default_factory=list)


class Infrastructure(StrictModel):
    grid_power: Literal["online", "unstable", "offline"] = "online"
    internet_cell: Literal["online", "degraded", "offline"] = "online"
    tap_water: Literal["online", "low_pressure", "offline", "pipes_burst"] = "online"
    heating: Literal["online", "cooling", "offline"] = "online"
    food_status: Literal[
        "fresh", "perishables_spoiling", "perishables_rotten", "canned_only"
    ] = "fresh"
    fuel_gasoline: Literal["fresh", "degrading", "unreliable", "dead"] = "fresh"
    fuel_diesel: Literal["fresh", "degrading", "gelled", "dead"] = "fresh"
    fuel_lpg: Literal["viable", "low_evaporation_cold"] = "viable"
    city_hazards: list[str] = Field(default_factory=list)


class InfraChange(StrictModel):
    field: str
    label: str
    before: str
    after: str


class ActiveThreat(StrictModel):
    id: str
    description: str
    urgency: Urgency
    location_id: str | None = None


class Squad(StrictModel):
    id: str
    creator_player_id: str
    goal_text: str


class PlayerSubmission(StrictModel):
    player_id: str
    squad_id: str | None = None
    action_text: str = ""
    secret_intent: str = ""
    is_ready: bool = False


# ---------------------------------------------------------------------------
# Dice, Decay, Event, Delta models
# ---------------------------------------------------------------------------


class RollModifiers(StrictModel):
    help: int = 0
    state: int = 0
    secret: int = 0


class RollResult(StrictModel):
    roll_id: str
    kind: RollKind
    squad_id: str | None = None
    player_id: str | None = None
    participant_ids: list[str] = Field(default_factory=list)
    natural_roll: int
    modifiers: RollModifiers = Field(default_factory=RollModifiers)
    modifier_total: int
    effective_roll: int
    roll_band: RollBand
    is_public: bool = True
    label: str = ""


class TurnRolls(StrictModel):
    public_rolls: list[RollResult] = Field(default_factory=list)
    secret_rolls: dict[str, RollResult] = Field(default_factory=dict)
    defense_rolls: dict[str, RollResult] = Field(default_factory=dict)


class RandomEventDirective(StrictModel):
    id: str
    tone: EventTone
    directive: str


class DecayResult(StrictModel):
    immediate_world_events: list[str] = Field(default_factory=list)
    background_transitions: list[str] = Field(default_factory=list)
    infra_changes: list[InfraChange] = Field(default_factory=list)
    weather_changed: bool = False
    season_changed: bool = False


class PlayerTurnDelta(StrictModel):
    hp_delta: int = 0
    hp_after: int = 100
    stress_delta: int = 0
    stress_after: int = 35
    items_added: list[str] = Field(default_factory=list)
    items_removed: list[str] = Field(default_factory=list)
    items_dropped: list[str] = Field(default_factory=list)
    items_overflowed: list[str] = Field(default_factory=list)
    injuries_added: list[str] = Field(default_factory=list)
    injuries_healed: list[str] = Field(default_factory=list)
    skills_upgraded: list[str] = Field(default_factory=list)
    moved_to_name: str | None = None


# ---------------------------------------------------------------------------
# LLM Output models (strict: true compatible — zero free-form dicts)
# ---------------------------------------------------------------------------


class PlayerOp(StrictModel):
    player_id: str
    move_to_location_id: str | None = None
    hp_delta: int = 0
    stress_delta: int = 0
    add_carried: list[str] = Field(default_factory=list)
    remove_carried: list[str] = Field(default_factory=list)
    drop_carried: list[str] = Field(default_factory=list)
    add_injury_name: str | None = None
    add_injury_severity: InjurySeverity | None = None
    add_injury_hours: int | None = None
    heal_injuries: list[str] = Field(default_factory=list)
    reduce_injury_hours: int = 0
    skill_up: SkillName | None = None
    set_status: PlayerStatus | None = None


class LocationOp(StrictModel):
    location_id: str
    is_new: bool = False
    name: str | None = None
    type: LocationType | None = None
    distance_note: str | None = None
    is_base: bool | None = None
    heat_source: HeatSource | None = None
    water_source: WaterSource | None = None
    power_source: PowerSource | None = None
    food_delta: int = 0
    water_delta: int = 0
    meds_delta: int = 0
    add_stash: list[str] = Field(default_factory=list)
    remove_stash: list[str] = Field(default_factory=list)
    clear_features: bool = False
    add_features: list[str] = Field(default_factory=list)
    notes: str | None = None


class VehicleOp(StrictModel):
    vehicle_id: str
    is_new: bool = False
    name: str | None = None
    fuel_type: FuelType | None = None
    fuel_pct: int | None = None
    condition: VehicleCondition | None = None
    location_id: str | None = None


class ThreatOp(StrictModel):
    action: Literal["add", "resolve"]
    threat_id: str
    description: str | None = None
    urgency: Urgency | None = None
    location_id: str | None = None


class EnvironmentPatch(StrictModel):
    region: str | None = None
    weather: str | None = None
    temperature_c: int | None = None


class FactItem(StrictModel):
    text: str
    visibility: Literal["public", "private"]
    visible_to_player_ids: list[str]


class PlayerPrivateNote(StrictModel):
    player_id: str
    note: str


class ArbiterOutput(StrictModel):
    reasoning_brief: str
    player_ops: list[PlayerOp]
    location_ops: list[LocationOp]
    vehicle_ops: list[VehicleOp]
    threat_ops: list[ThreatOp]
    add_archives: list[str]
    add_canon_facts: list[str]
    environment: EnvironmentPatch | None
    facts: list[FactItem] = Field(..., min_length=1)
    player_notes: list[PlayerPrivateNote]
    chronicle_public_entry: str
    secret_log_entries: list[str]
    next_turn_hook_idea: str


class NarratorOutput(StrictModel):
    headline: str
    public_summary: str
    next_turn_hook: str


class PlayerEpilogue(StrictModel):
    player_id: str
    name: str
    fate: str


class EpilogueOutput(StrictModel):
    title: str
    group_fate: str
    player_fates: list[PlayerEpilogue]
    secrets_revealed: list[str]


class PatchReport(StrictModel):
    warnings: list[str] = Field(default_factory=list)
    applied_ops: int = 0
    skipped_ops: int = 0
    newly_dead_player_ids: list[str] = Field(default_factory=list)
    public_facts: list[FactItem] = Field(default_factory=list)
    private_facts: list[FactItem] = Field(default_factory=list)
    player_deltas: dict[str, PlayerTurnDelta] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# Root GameState
# ---------------------------------------------------------------------------


class GameState(StrictModel):
    room_code: str
    turn: int = 0
    turn_version: int = 0
    phase: GamePhase = "LOBBY"
    pvp_enabled: bool = True
    prologue_text: str = ""

    # Survival time goal & sandbox mode
    target_years: int = 0
    target_months: int = 0
    target_days: int = 10
    target_hours: int = 240
    sandbox_mode: bool = False
    epilogue_reason: EpilogueReason | None = None
    can_continue_sandbox: bool = False

    # Concrete calendar time & environment
    start_datetime: str = "2026-12-15T20:00"
    current_datetime: str = "2026-12-15T20:00"
    elapsed_hours: int = 4
    current_step_hours: int = 4
    display_date: str = "15 декабря 2026, 20:00"
    time_of_day: TimeOfDay = "evening"
    season: Season = "winter"
    region: str = "Томская область"
    weather: str = "Пасмурно, без осадков"
    temperature_c: int = -15
    freezing_without_heat_hours: int = 0

    infrastructure: Infrastructure = Field(default_factory=Infrastructure)
    knowledge_archives: list[str] = Field(default_factory=list)
    locations: list[Location] = Field(default_factory=list)
    vehicles: list[Vehicle] = Field(default_factory=list)
    players: list[Player] = Field(default_factory=list)
    active_threats: list[ActiveThreat] = Field(default_factory=list)

    # Current turn data
    squads: list[Squad] = Field(default_factory=list)
    submissions: list[PlayerSubmission] = Field(default_factory=list)
    pending_rolls: TurnRolls | None = None
    last_public_rolls: list[RollResult] = Field(default_factory=list)
    last_secret_rolls: dict[str, RollResult] = Field(default_factory=dict)
    last_narrative: NarratorOutput | None = None
    previous_summary: str = ""
    last_player_notes: dict[str, str] = Field(default_factory=dict)
    last_player_deltas: dict[str, PlayerTurnDelta] = Field(default_factory=dict)
    last_random_event_tone: EventTone | None = None
    last_infra_changes: list[InfraChange] = Field(default_factory=list)

    # Memory & auto-logging
    canon_facts: list[str] = Field(default_factory=list)
    chronicle_recent: list[str] = Field(default_factory=list)
    chronicle_archive: list[str] = Field(default_factory=list)
    secret_log: list[str] = Field(default_factory=list)
    last_event_id: str | None = None
    last_complication_ids: list[str] = Field(default_factory=list)
    log_filename: str = ""


# ---------------------------------------------------------------------------
# Strict JSON Schema helper for OpenRouter response_format
# ---------------------------------------------------------------------------


def _normalize_strict_node(node: Any) -> Any:
    if isinstance(node, list):
        return [_normalize_strict_node(item) for item in node]
    if not isinstance(node, dict):
        return node

    # OpenAI / OpenRouter strict mode rejects sibling keys alongside $ref
    if "$ref" in node:
        return {"$ref": node["$ref"]}

    cleaned: dict[str, Any] = {}
    for key, value in node.items():
        if key == "default":
            continue
        cleaned[key] = _normalize_strict_node(value)

    if cleaned.get("type") == "object" or "properties" in cleaned:
        props = cleaned.get("properties")
        if not isinstance(props, dict) or not props:
            raise ValueError(
                f"Strict JSON Schema forbids free-form or empty objects: {cleaned!r}"
            )
        addl = cleaned.get("additionalProperties")
        if addl is not None and addl is not False:
            raise ValueError(
                f"Strict JSON Schema forbids additionalProperties={addl!r} in {cleaned!r}"
            )
        cleaned["type"] = "object"
        cleaned["additionalProperties"] = False
        cleaned["required"] = list(props.keys())

    return cleaned


def to_strict_json_schema(model_cls: type[BaseModel]) -> dict[str, Any]:
    """Generate an OpenAI/OpenRouter strict:true compatible JSON Schema for a model."""
    raw = deepcopy(model_cls.model_json_schema())
    normalized = _normalize_strict_node(raw)
    if not isinstance(normalized, dict):
        raise ValueError("Top-level schema must be an object")
    return normalized
