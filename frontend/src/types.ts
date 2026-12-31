export type Season = 'winter' | 'spring' | 'summer' | 'autumn';
export type TimeOfDay = 'morning' | 'day' | 'evening' | 'night';
export type GamePhase = 'LOBBY' | 'PLANNING' | 'RESOLVING' | 'REVIEW' | 'EPILOGUE';
export type Gender = 'M' | 'F';
export type PlayerStatus = 'active' | 'incapacitated' | 'dead';
export type EpilogueReason = 'goal_reached' | 'all_dead' | 'manual';
export type EventTone = 'positive' | 'negative' | 'atmospheric';
export type ResourceLevel = 'empty' | 'critical' | 'low' | 'enough' | 'abundant';
export type RollBand =
  | 'critical_fail'
  | 'fail'
  | 'fail_with_silver_lining'
  | 'success_with_cost'
  | 'success'
  | 'critical_success';

export type SkillKey =
  | 'driving'
  | 'medicine'
  | 'mechanics'
  | 'electronics'
  | 'crafting'
  | 'survival';

export interface PlayerSkills {
  driving: number;
  medicine: number;
  mechanics: number;
  electronics: number;
  crafting: number;
  survival: number;
}

export interface Injury {
  id: string;
  name: string;
  severity: 'minor' | 'major' | 'critical';
  hours_remaining: number;
}

export interface PublicPlayer {
  id: string;
  is_bot: boolean;
  name: string;
  age: number | null;
  gender: Gender | null;
  status: PlayerStatus;
  is_afk: boolean;
  location_id: string;
  hp: number;
  stress: number;
  injuries: Injury[];
  skills: PlayerSkills;
  carried: string[];
  token?: string;
}

export interface PublicLocation {
  id: string;
  name: string;
  type: 'urban' | 'suburban' | 'rural' | 'wilderness' | 'transit';
  is_base: boolean;
  distance_note: string;
  heat_source: 'central' | 'stove_wood' | 'gas_heater' | 'none';
  water_source: 'tap' | 'well' | 'river' | 'rain_filter' | 'none';
  power_source: 'grid' | 'generator' | 'solar' | 'none';
  features: string[];
  food_level: ResourceLevel;
  water_level: ResourceLevel;
  meds_level: ResourceLevel;
  stash: string[];
  notes: string;
}

export interface Vehicle {
  id: string;
  name: string;
  fuel_type: 'gasoline' | 'diesel' | 'lpg';
  fuel_pct: number;
  condition: 'ok' | 'damaged' | 'broken';
  location_id: string;
}

export interface InfraChange {
  field: string;
  label: string;
  before: string;
  after: string;
}

export interface Infrastructure {
  grid_power: 'online' | 'unstable' | 'offline';
  internet_cell: 'online' | 'degraded' | 'offline';
  tap_water: 'online' | 'low_pressure' | 'offline' | 'pipes_burst';
  heating: 'online' | 'cooling' | 'offline';
  food_status: 'fresh' | 'perishables_spoiling' | 'perishables_rotten' | 'canned_only';
  fuel_gasoline: 'fresh' | 'degrading' | 'unreliable' | 'dead';
  fuel_diesel: 'fresh' | 'degrading' | 'gelled' | 'dead';
  fuel_lpg: 'viable' | 'low_evaporation_cold';
  city_hazards: string[];
}

export interface ActiveThreat {
  id: string;
  description: string;
  urgency: 'low' | 'medium' | 'high';
  location_id: string | null;
}

export interface Squad {
  id: string;
  creator_player_id: string;
  goal_text: string;
}

export interface ReadinessEntry {
  player_id: string;
  squad_id: string | null;
  is_ready: boolean;
  action_text: string | null;
}

export interface RollModifiers {
  help: number;
  state: number;
  secret: number;
}

export interface HostPublicRoll {
  label: string;
  kind: 'squad' | 'solo' | 'secret' | 'defense';
  participant_ids: string[];
  effective_roll: number;
  roll_band: RollBand;
  is_crit: boolean;
}

export interface RollResult {
  roll_id: string;
  kind: 'squad' | 'solo' | 'secret' | 'defense';
  squad_id: string | null;
  player_id: string | NoneOrString;
  participant_ids: string[];
  natural_roll: number;
  modifiers: RollModifiers;
  modifier_total: number;
  effective_roll: number;
  roll_band: RollBand;
  is_public: boolean;
  label: string;
}

type NoneOrString = string | null;

export interface PlayerTurnDelta {
  hp_delta: number;
  hp_after: number;
  stress_delta: number;
  stress_after: number;
  items_added: string[];
  items_removed: string[];
  items_dropped: string[];
  items_overflowed: string[];
  injuries_added: string[];
  injuries_healed: string[];
  skills_upgraded: string[];
  moved_to_name: string | null;
}

export interface NarratorOutput {
  headline: string;
  public_summary: string;
  next_turn_hook: string;
}

export interface PlayerEpilogue {
  player_id: string;
  name: string;
  fate: string;
}

export interface EpilogueOutput {
  title: string;
  group_fate: string;
  player_fates: PlayerEpilogue[];
  secrets_revealed?: string[];
}

export interface EpilogueSecretsResponse {
  room_code: string;
  secret_log: string[];
  secrets_revealed: string[];
}

export interface SharedWorldView {
  room_code: string;
  turn: number;
  planning_turn: number;
  target_years: number;
  target_months: number;
  target_days: number;
  target_hours: number;
  sandbox_mode: boolean;
  epilogue_reason: EpilogueReason | null;
  can_continue_sandbox: boolean;
  turn_version: number;
  phase: GamePhase;
  pvp_enabled: boolean;
  has_pending_rolls: boolean;
  prologue_text: string;
  start_datetime: string;
  current_datetime: string;
  elapsed_hours: number;
  current_step_hours: number;
  display_date: string;
  time_of_day: TimeOfDay;
  season: Season;
  region: string;
  weather: string;
  temperature_c: number;
  infrastructure: Infrastructure;
  knowledge_archives: string[];
  locations: PublicLocation[];
  vehicles: Vehicle[];
  players: PublicPlayer[];
  active_threats: ActiveThreat[];
  squads: Squad[];
  readiness: ReadinessEntry[];
  last_public_rolls: HostPublicRoll[];
  last_narrative: NarratorOutput | null;
  last_random_event_tone: EventTone | null;
  last_infra_changes: InfraChange[];
  epilogue: EpilogueOutput | null;
  canon_facts: string[];
  chronicle_recent: string[];
  chronicle_archive: string[];
}

export interface HostStateView extends SharedWorldView {
  role_view: 'host';
}

export interface PlayerSubmissionView {
  player_id: string;
  squad_id: string | null;
  action_text: string;
  secret_intent: string;
  is_ready: boolean;
}

export interface PlayerStateView extends SharedWorldView {
  role_view: 'player';
  me: PublicPlayer;
  my_submission: PlayerSubmissionView;
  my_public_roll: RollResult | null;
  my_secret_roll: RollResult | null;
  my_private_note: string | null;
  my_turn_delta: PlayerTurnDelta | null;
}

export interface RawLocation {
  id: string;
  name: string;
  resources: {
    food_rations: number;
    water_rations: number;
    meds: number;
  };
  stash: string[];
  water_source: string;
  heat_source: string;
  power_source: string;
  type: string;
  is_base: boolean;
  distance_note: string;
  features: string[];
  notes: string;
}

export interface AdminLLMAttempt {
  stage: string;
  model: string;
  response_mode: string;
  status_code: number | null;
  finish_reason: string | null;
  latency_ms: number;
  prompt_tokens: number | null;
  completion_tokens: number | null;
  reasoning_tokens?: number;
  error: string | null;
}

export interface AdminLLMTrace {
  step_hours?: number;
  arbiter_model?: string;
  arbiter_fallback_json_object?: boolean;
  arbiter_attempts?: AdminLLMAttempt[];
  narrator_model?: string;
  narrator_fallback_json_object?: boolean;
  narrator_attempts?: AdminLLMAttempt[];
  pre_warnings?: string[];
  patch_warnings?: string[];
  applied_ops?: number;
  skipped_ops?: number;
  error?: string;
  attempts?: AdminLLMAttempt[];
  [key: string]: unknown;
}

export interface AdminTurnRecord {
  id: number;
  room_code: string;
  turn_number: number;
  status: string;
  actions: unknown;
  rolls: unknown;
  llm_trace: AdminLLMTrace | null;
  narrative: unknown;
  created_at: string;
}

export interface AdminStateView {
  role_view: 'admin';
  state: {
    room_code: string;
    phase: GamePhase;
    turn: number;
    target_years: number;
    target_months: number;
    target_days: number;
    target_hours: number;
    sandbox_mode: boolean;
    epilogue_reason: EpilogueReason | null;
    can_continue_sandbox: boolean;
    log_filename: string;
    start_datetime: string;
    current_datetime: string;
    elapsed_hours: number;
    current_step_hours: number;
    display_date: string;
    region: string;
    weather: string;
    temperature_c: number;
    pvp_enabled: boolean;
    infrastructure: Infrastructure;
    players: PublicPlayer[];
    locations: RawLocation[];
    vehicles: Vehicle[];
    active_threats: ActiveThreat[];
    canon_facts: string[];
    chronicle_recent: string[];
    chronicle_archive: string[];
    secret_log: string[];
    squads: Squad[];
    submissions: PlayerSubmissionView[];
    pending_rolls: {
      public_rolls: RollResult[];
      secret_rolls: Record<string, RollResult>;
      defense_rolls: Record<string, RollResult>;
    } | null;
    last_public_rolls: RollResult[];
    last_secret_rolls: Record<string, RollResult>;
    last_narrative: NarratorOutput | null;
    last_player_notes: Record<string, string>;
    last_player_deltas: Record<string, PlayerTurnDelta>;
    last_random_event_tone: EventTone | null;
    last_infra_changes: InfraChange[];
  };
  epilogue: EpilogueOutput | null;
  turns: AdminTurnRecord[];
}

export interface RollsReadyEvent {
  turn: number;
  public_rolls: HostPublicRoll[];
  my_public_roll?: RollResult | null;
  secret_roll?: RollResult | null;
  secret_rolls?: Record<string, RollResult>;
  defense_rolls?: Record<string, RollResult>;
}

export interface CountdownStartedEvent {
  seconds: number;
  ends_at: string;
}
