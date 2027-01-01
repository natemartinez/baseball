import type {
  Gameday2DPitchPacket,
  ExecutionTelemetry,
  TimingTier,
  PitcherAbilityTier,
  PitchAnimation,
} from './gameday';
export * from './gameday';

// ─── Strike Zone Constants ────────────────────────────────────────────────────

export const STRIKE_ZONES = {
  // 9 Inner Zones (3×3 grid)
  UPPER_IN: 'upper-in',
  UPPER_MIDDLE: 'upper-middle',
  UPPER_AWAY: 'upper-away',
  MIDDLE_IN: 'middle-in',
  HEART: 'heart',
  MIDDLE_AWAY: 'middle-away',
  LOWER_IN: 'lower-in',
  LOWER_MIDDLE: 'lower-middle',
  LOWER_AWAY: 'lower-away',
  // 4 Chase Zones (outer boundary)
  CHASE_HIGH: 'chase-high',
  CHASE_LOW: 'chase-low',
  CHASE_IN: 'chase-in',
  CHASE_AWAY: 'chase-away',
} as const;

export type ZoneId = (typeof STRIKE_ZONES)[keyof typeof STRIKE_ZONES];

export const INNER_ZONES: ZoneId[] = [
  STRIKE_ZONES.UPPER_IN,
  STRIKE_ZONES.UPPER_MIDDLE,
  STRIKE_ZONES.UPPER_AWAY,
  STRIKE_ZONES.MIDDLE_IN,
  STRIKE_ZONES.HEART,
  STRIKE_ZONES.MIDDLE_AWAY,
  STRIKE_ZONES.LOWER_IN,
  STRIKE_ZONES.LOWER_MIDDLE,
  STRIKE_ZONES.LOWER_AWAY,
];

export const CHASE_ZONES: ZoneId[] = [
  STRIKE_ZONES.CHASE_HIGH,
  STRIKE_ZONES.CHASE_LOW,
  STRIKE_ZONES.CHASE_IN,
  STRIKE_ZONES.CHASE_AWAY,
];

export const ALL_ZONES: ZoneId[] = [...INNER_ZONES, ...CHASE_ZONES];

export const EDGE_ZONES: ZoneId[] = [
  STRIKE_ZONES.UPPER_IN,
  STRIKE_ZONES.UPPER_AWAY,
  STRIKE_ZONES.LOWER_IN,
  STRIKE_ZONES.LOWER_AWAY,
];

export function isStrike(zone: string): boolean {
  return INNER_ZONES.includes(zone as ZoneId);
}

export function isEdge(zone: string): boolean {
  return EDGE_ZONES.includes(zone as ZoneId);
}

// ─── Enums ────────────────────────────────────────────────────────────────────

export type PitchResultType =
  | 'BALL'
  | 'CALLED_STRIKE'
  | 'SWINGING_STRIKE'
  | 'FOUL'
  | 'IN_PLAY_OUT'
  | 'SINGLE'
  | 'DOUBLE'
  | 'TRIPLE'
  | 'HOME_RUN'
  | 'HIT_BY_PITCH'
  | 'FIELDERS_CHOICE'
  | 'DOUBLE_PLAY'
  | 'ERROR';

export type BatterDecision = 'TAKE' | 'SWING';

/** One exact pitch + target entry in a Batting Practice drill playlist. */
export interface BattingDrillEntry {
  id: string;
  pitchName: string;
  targetX: number;
  targetZ: number;
  targetZone?: string;
}

/** A Rapier bat–ball contact report from Batting Practice. */
export interface SwingContactReport {
  contacted: boolean;
  exit_velocity_mph?: number;
  launch_angle_deg?: number;
  spray_angle_deg?: number;
  contact_offset_ft?: number;
  bat_speed_mph?: number;
  charge?: number;
  timing_offset_ms?: number;
}

/** Tapered cylinder segment along the bat from the handle. */
export interface BatSection {
  offset: number;
  length: number;
  radiusStart: number;
  radiusEnd: number;
}

/** Physical and timing profile of the active batter's bat from the backend. */
export interface BatSpec {
  batter_side: 'L' | 'R';
  bat_length_ft: number;
  sweet_spot_ft: number;
  contact_angle_rad: number;
  swing_speed_factor: number;
  restitution_base?: number;
  restitution_sweet?: number;
  contact_tolerance_ft?: number;
  sweep_s: number;
  dwell_s: number;
  follow_s: number;
  sections: BatSection[];
}

/** Pre-planned CPU swing parameters returned with a thrown pitch. */
export interface CpuSwingPlan {
  should_swing: boolean;
  aim_x: number;
  aim_y: number;
  timing_offset_ms: number;
  charge: number;
  batter_side: 'L' | 'R';
}

/** Player or AI swing input sent to resolve a pitch. */
export interface SwingInputPayload {
  aim_x: number;
  aim_y: number;
  timing_offset_ms: number;
  charge: number;
}

export type PitchIntent = 'STRIKE' | 'CHASE' | 'WASTE';

export type CommandQuality =
  | 'PINPOINT'
  | 'TARGET_EXECUTED'
  | 'SLIGHT_MISS'
  | 'MISTAKE_HANG'
  | 'WILD_MISS'
  | 'WASTE_EXECUTED';

// ─── Data Transfer Objects ────────────────────────────────────────────────────

export interface PlayerSummary {
  id: number;
  name: string;
  jersey_number: number;
  position: string;
  team: string;
  /** Player speed rating (0-100) copied from the originating Player object. */
  speed?: number;
}

export interface BatterGameStats {
  at_bats: number;
  hits: number;
  rbis: number;
  home_runs: number;
  runs: number;
  grounded_into_double_play: number;
}

export interface BatterInfo {
  id: number;
  name: string;
  jersey_number: number;
  position: string;
  team: string;
  /** Batting side: R, L, or S (switch). */
  handedness?: 'R' | 'L' | 'S';
  /** Player speed rating (0-100) from the same snapshot used for baserunning. */
  speed?: number;
  power: number;
  contact: number;
  vision: number;
  traits: string[];
  sz_bot?: number;
  sz_top?: number;
  zone_xwoba: Record<string, number>;
  stats: BatterGameStats;
}

export interface StatcastMetrics {
  whiff_pct: number;
  chase_pct: number;
  gb_pct: number;
  stuff_plus: number;
  zone_pct: number;
  run_value: number;
}

export interface PitchArsenalItem {
  id?: string;
  name: string;
  category?: string;
  velocity_mph: number;
  velocity_min_mph?: number;
  velocity_max_mph?: number;
  velocity_display?: string;
  spin_rpm: number;
  spin_rate_rpm?: number;
  spin_axis_deg?: number;
  break_rating: number;
  control_rating: number;
  command?: number;
  /** Statcast movement (inches). Positive HB = glove side (RHP convention). */
  horizontal_break_in?: number;
  induced_vertical_break_in?: number;
  tunnel_partners?: string[];
  statcast: StatcastMetrics;
  menu_badge?: { label: string; value: string } | null;
  animation?: PitchAnimation;
}

export interface PitcherGameStats {
  pitches_thrown: number;
  strikeouts: number;
  walks: number;
  hits_allowed: number;
  runs_allowed: number;
}

export interface MotionBio {
  arm_slot: string;
  arm_slot_angle_deg: number;
  release_point_ft: { x: number; y: number; z: number };
}

export interface PitcherInfo {
  id: number;
  name: string;
  jersey_number: number;
  position: string;
  team: string;
  /** Throwing hand. */
  throws?: 'R' | 'L';
  /** Release slot in feet (optional per-pitcher override). */
  release?: { x: number; y: number; z: number };
  motion_bio?: MotionBio;
  consistency?: number;
  release_point_ft?: { x: number; y: number; z: number };
  release_consistency?: number;
  arm_slot?: string;
  arm_slot_angle_deg?: number;
  stamina?: number;
  composure?: number;
  break_rating: number;
  velocity_rating: number;
  arm_strength: number;
  control: number;
  arsenal: PitchArsenalItem[];
  stats: PitcherGameStats;
}

export interface Score {
  home: number;
  away: number;
}

export interface Bases {
  first: PlayerSummary | null;
  second: PlayerSummary | null;
  third: PlayerSummary | null;
}

export type BaserunningControlMode = 'AUTO' | 'MANUAL';

export interface BaserunningControl {
  home: BaserunningControlMode;
  away: BaserunningControlMode;
}

export type RunnerDecisionIntent = 'AUTO' | 'ADVANCE' | 'HOLD' | 'TAG_UP' | 'RETURN';

export interface RunnerDecision {
  decision_id: string;
  runner_id: number | string | null;
  runner_name: string;
  from_base: 'first' | 'second' | 'third' | string;
  target_base: string;
  kind: 'EXTRA_BASE' | 'TAG_UP' | string;
  options: RunnerDecisionIntent[];
  auto_intent: RunnerDecisionIntent;
}

export interface BaserunningControlRequest {
  team: 'home' | 'away';
  mode: BaserunningControlMode;
}

export interface ResolveRunnerDecisionsRequest {
  runner_decisions: Record<string, RunnerDecisionIntent>;
  action_id?: string;
  prefer_patch?: boolean;
  client_state_revision?: number;
}

export interface BaserunningEventTelemetry {
  runner_id: number | string | null;
  start_base: string | null;
  end_base: string | null;
  reason: string | null;
  safe: boolean | null;
}

export interface BaserunningTelemetry {
  runs: number;
  rbi: number;
  outs_recorded: number;
  events: BaserunningEventTelemetry[];
  run_scorers: Array<{ id: number | string | null; name: string | null }>;
  out_runners: Array<{ id: number | string | null; name: string | null }>;
  double_play: boolean;
  fielders_choice: boolean;
  error: string | null;
  sac_fly: boolean;
  result_override: string | null;
}

export interface PitchOptionWeight {
  pitch_name: string;
  weight: number;
  probability_pct: number;
  rank: number;
  is_most_likely: boolean;
  is_least_likely: boolean;
  reasoning: string;
  statcast: StatcastMetrics;
}

export interface ZoneOptionWeight {
  zone: string;
  weight: number;
  probability_pct: number;
  rank: number;
  is_strike: boolean;
  zone_type: 'HOT_ZONE' | 'COLD_ZONE' | 'NEUTRAL_ZONE' | 'CHASE_ZONE';
  is_most_likely: boolean;
  is_least_likely: boolean;
}

export interface ManagerOverrides {
  pitch_intent?: string | null;
  batter_approach?: string | null;
  defense_alignment?: string | null;
}

export interface StrategyIntentDecision {
  strategy_name: string;
  situation_tag: 'BASES_LOADED' | 'DOUBLE_PLAY_SITUATION' | 'SCORING_POSITION' | 'BASES_EMPTY';
  count_context: string;
  rationale: string;
  recommended_pitch: string;
  recommended_zone: string;
  pitch_weights: PitchOptionWeight[];
  zone_weights: ZoneOptionWeight[];
  command_quality?: CommandQuality;
  team_adjustments?: {
    team_abbr?: string;
    philosophy_label?: string;
    active_triggers?: string[];
  };
}

export interface TeamAnalyticsProfile {
  pitch_category_multipliers: Record<string, number>;
  zone_type_multipliers: Record<string, number>;
  platoon_strictness: number;
  chase_aggression: number;
  plate_patience_logit: number;
  shift_aggressiveness: number;
  baserunning_aggression: number;
}

export interface TeamManagerProfile {
  aggression_when_behind: number;
  momentum_sensitivity: number;
  infield_in_bias: number;
  no_doubles_bias: number;
}

export interface TeamStrategyProfile {
  team_id?: number | null;
  team_abbr: string;
  team_name: string;
  philosophy_label: string;
  analytics: TeamAnalyticsProfile;
  manager: TeamManagerProfile;
}

export interface ActiveDefenseFielder {
  position_id: string;
  player_id: number | null;
  player_name: string;
  x: number;
  y: number;
  depth_ft: number;
  /** Player speed rating carried from the fielder's Player object. */
  speed?: number;
  /** Hydrated top sprint speed (ft/s) from the fielder's Player object. */
  sprint_speed_fps?: number;
  reaction_delay_s?: number;
  route_efficiency?: number;
  fielding?: number;
  range?: number;
  reaction?: number;
  baseball_iq?: number;
  arm_strength?: number;
  transfer_speed?: number;
}

export interface ActiveDefensePayload {
  alignment: string;
  alignment_reason: string;
  fielders: Record<string, ActiveDefenseFielder>;
  catcher?: ActiveDefenseFielder;
}

export interface BoxScoreBatterLine {
  batting_order: number;
  id: number;
  name: string;
  jersey_number: number;
  position: string;
  team: string;
  at_bats: number;
  hits: number;
  rbis: number;
  home_runs: number;
  runs: number;
  grounded_into_double_play: number;
}

export interface BoxScorePitcherLine {
  id: number;
  name: string;
  jersey_number: number;
  position: string;
  team: string;
  pitches_thrown: number;
  strikeouts: number;
  walks: number;
  hits_allowed: number;
  runs_allowed: number;
}

export interface TeamBoxScore {
  team_name: string;
  runs: number;
  hits: number;
  batters: BoxScoreBatterLine[];
  pitchers: BoxScorePitcherLine[];
}

export interface BoxScore {
  away: TeamBoxScore;
  home: TeamBoxScore;
}

export interface GameState {
  inning: number;
  top_bottom: 'TOP' | 'BOT';
  outs: number;
  balls: number;
  strikes: number;
  score: Score;
  bases: Bases;
  current_batter: BatterInfo;
  current_pitcher: PitcherInfo;
  game_over: boolean;
  home_team: string;
  away_team: string;
  win_probability?: number;
  strategy_intent?: StrategyIntentDecision;
  team_strategies?: Record<string, TeamStrategyProfile>;
  active_defense?: ActiveDefensePayload;
  box_score?: BoxScore;
  state_revision?: number;
  rules_version?: string;
  baserunning_control?: BaserunningControl;
}

export type BattedBallSample = [number, number, number, number?];

export type TrajectoryEventType =
  | 'TOUCHDOWN'
  | 'BOUNCE'
  | 'WALL_HIT'
  | 'OVER_WALL_HR'
  | 'DEFLECT'
  | 'REST';

export interface TrajectoryEvent {
  t: number;
  type: TrajectoryEventType;
  p: [number, number, number];
}

export interface ThrowTelemetry {
  thrower_id: string;
  receiver_id?: string | null;
  target_base?: string | null;
  target_point?: [number, number, number] | null;
  throw_start_time_s: number;
  ball_arrival_time_s: number;
  is_error?: boolean;
  error_type?: string | null;
  is_cutoff?: boolean;
  is_unassisted?: boolean;
  out_attempt?: boolean;
  runner_id?: number | string | null;
  runner_arrival_time_s?: number | null;
  margin_s?: number | null;
  is_out?: boolean | null;
  samples?: BattedBallSample[];
  [key: string]: unknown;
}

export interface PossessionTelemetry {
  fielder_id?: string | null;
  possession_time_s?: number | null;
  eligible_infielder?: boolean;
  settle_end_time_s?: number | null;
}

export interface FieldingRoleAssignment {
  fielder_id: string;
  target: [number, number];
}

export interface FieldingCutoffRole {
  fielder_id: string;
  target: [number, number];
  intended_base: string;
}

export interface FieldingRolesTelemetry {
  pursuer: string;
  cutoff: FieldingCutoffRole | null;
  covers: Record<string, FieldingRoleAssignment>;
}

export interface BattedBallTelemetry {
  exit_velocity_mph: number;
  launch_angle_deg: number;
  spray_angle_deg: number;
  hang_time_s: number;
  apex_height_ft: number;
  distance_ft: number;
  landing_x_ft: number;
  landing_y_ft: number;
  sample_count: number;
  samples: BattedBallSample[];
  fielded?: boolean;
  fielder_id?: string | null;
  fielder_name?: string | null;
  fielding_type?: string | null;
  fielder_start?: [number, number] | null;
  intercept_point?: [number, number, number] | null;
  chase_speed_fps?: number | null;
  reaction_delay_s?: number | null;
  direction_angle_deg?: number | null;
  model_version: string;
  events?: TrajectoryEvent[] | null;
  backspin_rpm?: number | null;
  sidespin_rpm?: number | null;
  outcome_locked?: boolean;
  resolution_mode?: 'locked' | 'contested';
  is_clean_hit?: boolean;
  force_play?: boolean;
  throws?: ThrowTelemetry[] | null;
  /** Compact legacy throw summary retained for older consumers. */
  throw?: ThrowTelemetry | null;
  throw_times_s?: Record<string, number> | null;
  possession?: PossessionTelemetry | null;
  play_end_time_s?: number | null;
  settle_window_s?: number | null;
  fielding_roles?: FieldingRolesTelemetry | null;
}

export interface PitchDetails {
  pitch_name: string;
  velocity_mph: number;
  spin_rpm: number;
  spin_axis_deg?: number;
  animation?: PitchAnimation;
  intended_zone?: string;
  actual_zone: string;
  /** Null while the pitch is in flight (throw phase). */
  batter_decision: BatterDecision | null;
  /** Null while the pitch is in flight (throw phase). */
  pitch_result: PitchResultType | null;
  exit_velocity_mph?: number;
  launch_angle_deg?: number;
  spray_angle_deg?: number | null;
  batted_ball?: BattedBallTelemetry | null;
  baserunning?: BaserunningTelemetry | null;
  description: string;
  strategy_name?: string;
  command_quality?: CommandQuality;
  statcast?: StatcastMetrics;
  gameday_packet?: Gameday2DPitchPacket;
  /** Present only when SWING_DECISION_TELEMETRY is enabled on the backend. */
  swing_decision?: Record<string, unknown>;
  execution?: ExecutionTelemetry;
  outcome_locked?: boolean;
  resolution_mode?: 'locked' | 'contested';
}

/** A pitch whose reaction and outcome have been revealed. */
export interface ResolvedPitchDetails extends PitchDetails {
  batter_decision: BatterDecision;
  pitch_result: PitchResultType;
}

export interface PitchResultResponse {
  pitch_details: ResolvedPitchDetails;
  game_state: GameState;
}

export interface PitchThrowResponse {
  status?: string;
  phase: 'THROWN';
  throw_id?: string;
  state_revision?: number;
  execution?: ExecutionTelemetry;
  /** Delivery telemetry only: reaction and outcome are intentionally null. */
  pitch_details: PitchDetails;
  game_state: GameState;
  gameday_packet?: Gameday2DPitchPacket;
  bat_spec?: BatSpec;
  cpu_swing_plan?: CpuSwingPlan | null;
  pitch?: PitchDetails;
  game?: GameState;
}

export interface PitchResolveResponse {
  phase: 'RESOLVED' | 'AWAITING_REACTION' | 'AWAITING_RUNNER_DECISIONS';
  status?: string;
  play_id?: string;
  state_revision?: number;
  outcome_locked?: boolean;
  resolution_mode?: 'locked' | 'contested';
  pitch_details?: ResolvedPitchDetails;
  game_state?: GameState;
  game?: GameState;
  state_patch?: Record<string, unknown>;
  base_state_revision?: number;
  patch_applied?: boolean;
  reaction_context?: BatterReactionContext;
  runner_decisions?: RunnerDecision[];
}

export interface BatterReactionContext {
  batter_id: number | null;
  batter_name: string;
  balls: number;
  strikes: number;
  outs: number;
  runners: [boolean, boolean, boolean];
  situation: string;
  delivery: Record<string, unknown>;
  zone_name: string;
  zone_category: string;
  is_strike: boolean;
  approach: string;
  ratings: Record<string, unknown>;
  pitch_sequence?: Array<Record<string, unknown>>;
  pitcher_ratings?: Record<string, unknown>;
  score_diff?: number;
  inning?: number;
}

export interface ApiErrorResponse {
  status: string;
  error_code: string;
  message: string;
  details?: Record<string, string>;
  timestamp: string;
}

export interface LineupPlayer {
  batting_order: number;
  player: PlayerSummary;
  ratings: string;
}

export interface TeamLineup {
  team_id: number;
  team_name: string;
  lineup: LineupPlayer[];
}

export interface TeamRotation {
  team_id: number;
  team_name: string;
  starters: PlayerSummary[];
  bullpen?: PlayerSummary[];
}

export interface InitialStateResponse {
  teams: string[];
  game: GameState | null;
  game_state?: GameState | null;
  lineups: TeamLineup[];
  rotations: TeamRotation[];
  state_revision?: number;
  rules_version?: string;
  status?: string;
  baserunning_control?: BaserunningControl;
}

export interface TeamDto {
  id: number;
  name: string;
  abbreviation?: string | null;
  strategy_profile?: TeamStrategyProfile;
  position_players?: Record<string, unknown>[];
  pitchers?: {
    starters: Record<string, unknown>[];
    bullpen: Record<string, unknown>[];
  };
}

export type TeamInfo = TeamDto;

export interface TeamsResponse {
  status: string;
  teams: TeamDto[];
  count: number;
}

export interface TeamRosterResponse {
  team_id: number;
  team_name: string;
  season: number;
  position_players: Record<string, unknown>[];
  pitchers: {
    starters: Record<string, unknown>[];
    bullpen: Record<string, unknown>[];
  };
}

// ─── Request Types ─────────────────────────────────────────────────────────────

export interface StartGameRequest {
  home_team_id: number;
  away_team_id: number;
  seed?: number;
}

export type SelectionMode = 'ai' | 'user';

export interface PitchRequest {
  selection_mode?: SelectionMode;
  pitch_name?: string;
  pitch_type?: string;
  pitch_intent?: PitchIntent;
  target_zone?: string;
  target_x?: number;
  target_z?: number;
  timing_tier?: TimingTier;
  timing_label?: string;
  pitch_effectiveness?: number;
}

export interface ResolvePitchRequest {
  batter_decision?: BatterDecision;
  batter_approach?: string;
  contact?: SwingContactReport;
  swing_input?: SwingInputPayload;
  action_id?: string;
  prefer_patch?: boolean;
  client_state_revision?: number;
}

export interface SwapLineupRequest {
  team: number;
  pos1: number;
  pos2: number;
}

export interface SwapRotationRequest {
  team: number;
  pos1: number;
  pos2: number;
}

// ─── Error Type ────────────────────────────────────────────────────────────────

export class BaseballApiError extends Error {
  constructor(
    public readonly errorResponse: ApiErrorResponse,
    public readonly httpStatusCode: number = 400,
  ) {
    super(`[${errorResponse.error_code}] ${errorResponse.message}`);
    this.name = 'BaseballApiError';
  }
}

// ─── Helpers ──────────────────────────────────────────────────────────────────

export function batterToPlayerSummary(batter: BatterInfo): PlayerSummary {
  return {
    id: batter.id,
    name: batter.name,
    jersey_number: batter.jersey_number,
    position: batter.position,
    team: batter.team,
  };
}

export function countRunners(bases: Bases): number {
  return (bases.first ? 1 : 0) + (bases.second ? 1 : 0) + (bases.third ? 1 : 0);
}
