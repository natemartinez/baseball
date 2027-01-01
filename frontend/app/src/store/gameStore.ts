import { create } from 'zustand';
import type {
  BaserunningControlMode,
  BatterDecision,
  BattingDrillEntry,
  GameState,
  InitialStateResponse,
  PitchResolveResponse,
  PitchThrowResponse,
  ResolvedPitchDetails,
  RunnerDecisionIntent,
  SwingContactReport,
  SwingInputPayload,
  TeamLineup,
  TeamRotation,
  ApiErrorResponse,
  TimingTier,
  TeamDto,
  TeamInfo,
  TeamStrategyProfile,
} from '../types/api';
import { STRIKE_ZONES, INNER_ZONES, CHASE_ZONES, BaseballApiError } from '../types/api';
import type {
  Gameday2DPitchPacket,
  SituationCategory,
} from '../types/gameday';
import { HttpGameService } from '../services/HttpGameService';
import { playBundleCache, playCacheKey } from '../services/clientCache';
import { runIdempotentRequest } from '../services/idempotentRetry';
import {
  getZoneNominalTarget,
  isRulebookStrike,
} from '../services/gamedayMath';
import { resolveBatterSide } from '../components/gamefield/battingMath';
import { calculateStrategyAndIntent } from '../services/strategyEngine';
import {
  calculateConfidenceDelta,
  applyHolisticConfidenceUpdate,
} from '../services/confidenceModel';
import {
  applyStarBarDelta,
  calculateStarBarDelta,
  isStrikeoutPitchResult,
  resolvePitchRatingState,
  type PitchRatingState,
} from '../services/pitchRatingModel';

function ensureStrategyIntent(game?: GameState | null): GameState | null | undefined {
  if (!game) return game;
  if (!game.strategy_intent) {
    return {
      ...game,
      strategy_intent: calculateStrategyAndIntent(game),
    };
  }
  return game;
}

export interface IndexedTeamsAndStrategies {
  teamsById: Record<number, TeamInfo>;
  teamStrategiesByKey: Record<string, TeamStrategyProfile>;
}

/** Builds O(1) lookup maps for teams and strategy profiles in a single O(N) pass. */
export function indexTeamsAndStrategies(teams: TeamInfo[]): IndexedTeamsAndStrategies {
  const teamsById: Record<number, TeamInfo> = {};
  const teamStrategiesByKey: Record<string, TeamStrategyProfile> = {};

  for (const team of teams) {
    teamsById[team.id] = team;
    const profile = team.strategy_profile;
    if (!profile) continue;

    teamStrategiesByKey[String(team.id)] = profile;
    const abbr = (team.abbreviation || profile.team_abbr || '').trim().toUpperCase();
    if (abbr) {
      teamStrategiesByKey[abbr] = profile;
    }
    const lowerName = (team.name || profile.team_name || '').trim().toLowerCase();
    if (lowerName) {
      teamStrategiesByKey[lowerName] = profile;
    }
  }

  return { teamsById, teamStrategiesByKey };
}

function mergeGameStrategies(
  target: Record<string, TeamStrategyProfile>,
  strategies?: Record<string, TeamStrategyProfile> | null,
): Record<string, TeamStrategyProfile> {
  if (!strategies) return target;
  for (const [key, profile] of Object.entries(strategies)) {
    if (!profile) continue;
    target[key] = profile;
    const lowerKey = key.trim().toLowerCase();
    if (lowerKey) {
      target[lowerKey] = profile;
    }
    if (profile.team_id != null) {
      target[String(profile.team_id)] = profile;
    }
    if (profile.team_abbr) {
      target[profile.team_abbr.trim().toUpperCase()] = profile;
    }
    if (profile.team_name) {
      target[profile.team_name.trim().toLowerCase()] = profile;
    }
  }
  return target;
}

/** Runs an async pre-load step and maps success/failure into React loading state. */
export async function runPreloadStep(
  loader: () => Promise<void>,
): Promise<{ isPreloading: false; preloadError: string | null }> {
  try {
    await loader();
    return { isPreloading: false, preloadError: null };
  } catch (err: unknown) {
    let message = 'Unable to pre-load teams and rosters.';
    if (err instanceof Error && err.message) {
      message = err.message;
    } else if (typeof err === 'string' && err) {
      message = err;
    }
    return { isPreloading: false, preloadError: message };
  }
}

/** Shared state reset when a seeded game is loaded from the Flask API. */
function seededGamePatch(
  response: InitialStateResponse,
  seed: number,
): Partial<GameUiState> {
  return {
    initialResponse: response,
    gameState: ensureStrategyIntent(response.game) as GameState | null,
    lineups: response.lineups,
    rotations: response.rotations,
    pitchFeed: [],
    currentAtBatPitches: [],
    lastPitchEndedAtBat: false,
    latestPitch: null,
    pitchPhase: 'IDLE',
    pendingThrow: null,
    pendingResolution: null,
    gamedayLog: [],
    customTargetCoords: null,
    activeSeed: seed,
    controlMode: 'PITCHING',
    battingDrill: null,
    isBattingDrillOpen: false,
    practiceSaved: null,
    isPlayerCardModalOpen: false,
    selectedPitchName: '',
    selectedTargetZone: STRIKE_ZONES.HEART,
    isPitching: false,
    errorMessage: null,
    errorEnvelope: null,
    pitcherStamina: {},
    pitcherConfidence: {},
    pitcherConsecutiveMisses: {},
    pitcherPitchRatings: {},
  };
}

// ─── UI State ─────────────────────────────────────────────────────────────────

export type LoadingState = 'idle' | 'loading' | 'success' | 'error';
export type PitchPhase =
  | 'IDLE'
  | 'IN_FLIGHT'
  | 'RESOLVING'
  | 'REACTING'
  | 'BATTED_BALL'
  | 'AWAITING_RUNNER_DECISIONS';
export type ControlMode = 'PITCHING' | 'BATTING';

export interface BattingDrillState {
  active: boolean;
  playing: boolean;
  entries: BattingDrillEntry[];
  index: number;
  pitchesThrown: number;
  loop: boolean;
  intervalMs: number;
}

interface PracticeSavedUi {
  pitchFeed: ResolvedPitchDetails[];
  gamedayLog: Gameday2DPitchPacket[];
  currentAtBatPitches: ResolvedPitchDetails[];
  latestPitch: ResolvedPitchDetails | null;
  lastPitchEndedAtBat: boolean;
}

export interface GameUiState {
  // Server / game data
  initialResponse: InitialStateResponse | null;
  gameState: GameState | null;
  pitchFeed: ResolvedPitchDetails[];
  /** Pitches in the current at-bat, oldest first (for numbered zone markers). */
  currentAtBatPitches: ResolvedPitchDetails[];
  /** True when the most recent pitch ended the at-bat. */
  lastPitchEndedAtBat: boolean;
  latestPitch: ResolvedPitchDetails | null;
  lineups: TeamLineup[];
  rotations: TeamRotation[];

  // Two-phase pitch reveal
  pitchPhase: PitchPhase;
  pendingThrow: PitchThrowResponse | null;
  pendingResolution: PitchResolveResponse | null;

  // Gameday Telemetry
  gamedayLog: Gameday2DPitchPacket[];
  customTargetCoords: { x: number; z: number } | null;

  // UI interaction state
  selectedPitchName: string;
  selectedTargetZone: string;
  isLineupDialogOpen: boolean;
  /** Seed used to start the current game; null for an unseeded game. */
  activeSeed: number | null;
  /** Player control mode; Batting Practice is web-only. */
  controlMode: ControlMode;
  battingDrill: BattingDrillState | null;
  isBattingDrillOpen: boolean;
  practiceSaved: PracticeSavedUi | null;

  // Strategy Menu
  isStrategyMenuOpen: boolean;

  // Team Selection & Pre-loaded Cache
  isTeamSelectionOpen: boolean;
  availableTeams: TeamDto[];
  teamsById: Record<number, TeamInfo>;
  teamStrategiesByKey: Record<string, TeamStrategyProfile>;
  selectedHomeTeamId: number | null;
  selectedAwayTeamId: number | null;

  // Settings Menu
  isSettingsMenuOpen: boolean;
  isRotationDialogOpen: boolean;
  isPitchFeedOpen: boolean;
  isTrajectoryOpen: boolean;
  isPlayerCardModalOpen: boolean;
  isBattedBallPaused: boolean;
  showDebugZones: boolean;

  // Loading / error
  loadingState: LoadingState;
  isPitching: boolean;
  errorMessage: string | null;
  errorEnvelope: ApiErrorResponse | null;

  // Pitcher in-game meters
  pitcherStamina: Record<number, number>;
  pitcherConfidence: Record<number, Record<string, number>>;
  pitcherConsecutiveMisses: Record<number, Record<string, number>>;
  /** Per-pitcher, per-pitch persistent star rating and star-progress bar. */
  pitcherPitchRatings: Record<number, Record<string, PitchRatingState>>;
}

// ─── Actions ──────────────────────────────────────────────────────────────────

export interface GameActions {
  // Lifecycle
  loadInitialState(): Promise<void>;
  startNewGame(homeTeamId?: number, awayTeamId?: number): Promise<void>;
  resetGame(): Promise<void>;
  toggleTeamSelection(open?: boolean): void;
  loadAvailableTeams(): Promise<void>;
  setSelectedHomeTeamId(id: number): void;
  setSelectedAwayTeamId(id: number): void;

  // Gameplay
  throwPitch(timingTier?: TimingTier, timingLabel?: string, pitchEffectiveness?: number): Promise<void>;
  prefetchResolvePitch(options?: {
    batterDecision?: BatterDecision;
    batterApproach?: string;
    contact?: SwingContactReport;
    swingInput?: SwingInputPayload;
  }): Promise<void>;
  resolvePitch(options?: {
    batterDecision?: BatterDecision;
    batterApproach?: string;
    contact?: SwingContactReport;
    swingInput?: SwingInputPayload;
  }): Promise<void>;
  revealPitch(): void;
  beginBattedBall(): void;
  completeBattedBall(): void;
  clearPendingPitch(): void;
  submitRunnerDecisions(decisions: Record<string, RunnerDecisionIntent>): Promise<void>;
  setBaserunningControl(team: 'home' | 'away', mode: BaserunningControlMode): Promise<void>;
  simAtBat(): Promise<void>;
  swapLineup(teamId: number, pos1: number, pos2: number): Promise<void>;
  swapRotation(teamId: number, pos1: number, pos2: number): Promise<void>;
  loadSeed(seed: number): Promise<void>;
  setControlMode(mode: ControlMode): void;
  startBattingDrill(
    entries: BattingDrillEntry[],
    options?: { loop?: boolean; intervalMs?: number },
  ): Promise<void>;
  pauseBattingDrill(): void;
  resumeBattingDrill(): void;
  updateBattingDrill(
    entries: BattingDrillEntry[],
    options?: { loop?: boolean; intervalMs?: number },
  ): void;
  endBattingDrill(): Promise<void>;
  throwDrillPitch(): Promise<void>;
  setBattingDrillOpen(open: boolean): void;

  // Gameday Telemetry
  setCustomTarget(coords: { x: number; z: number } | null): void;

  // Strategy Menu
  toggleStrategyMenu(open?: boolean): void

  // Settings Menu
  toggleSettingsMenu(open?: boolean): void
  togglePitchFeed(open?: boolean): void
  toggleTrajectory(open?: boolean): void
  togglePlayerCardModal(open?: boolean): void
  setBattedBallPaused(paused: boolean): void;
  toggleBattedBallPaused(): void;
  toggleDebugZones(): void;

  // UI mutations
  setSelectedPitchName(pitchName: string): void;
  setSelectedTargetZone(zone: string): void;
  setGloveTarget(x: number, z: number): void;
  setLineupDialogOpen(open: boolean): void;
  setRotationDialogOpen(open: boolean): void;
  clearError(): void;
}

// ─── Store ────────────────────────────────────────────────────────────────────

const api = new HttpGameService(
  process.env['EXPO_PUBLIC_API_URL'] || process.env['API_BASE_URL'],
);

let inFlightResolve: {
  actionId: string;
  promise: Promise<PitchResolveResponse>;
} | null = null;

function resolveActionIdForThrow(
  pendingThrow: PitchThrowResponse,
  gameState: GameState | null,
): string {
  return (
    pendingThrow.throw_id ??
    `resolve-${pendingThrow.game_state?.state_revision ?? gameState?.state_revision ?? 0}-${pendingThrow.gameday_packet?.meta?.pitchNumber ?? 0}`
  );
}

function executeResolveRequest(
  pendingThrow: PitchThrowResponse,
  gameState: GameState | null,
  battingDrillActive: boolean,
  actionId: string,
  options?: {
    batterDecision?: BatterDecision;
    batterApproach?: string;
    contact?: SwingContactReport;
    swingInput?: SwingInputPayload;
  },
): Promise<PitchResolveResponse> {
  const clientState = pendingThrow.game_state ?? gameState;
  const promise = runIdempotentRequest(async () =>
    battingDrillActive
      ? api.practiceResolvePitch({
          batterDecision: options?.batterDecision,
          batterApproach: options?.batterApproach,
          contact: options?.contact,
          swingInput: options?.swingInput,
          actionId,
        })
      : api.resolvePitch(
          options?.batterDecision,
          options?.batterApproach,
          options?.contact,
          options?.swingInput,
          {
            actionId,
            preferPatch: true,
            clientState,
          },
        ),
  );
  // Prevent unhandled-rejection warnings if cleared before resolvePitch consumes it
  promise.catch(() => {});
  return promise;
}

const initialState: GameUiState = {
  initialResponse: null,
  gameState: null,
  pitchFeed: [],
  currentAtBatPitches: [],
  lastPitchEndedAtBat: false,
  latestPitch: null,
  lineups: [],
  rotations: [],
  pitchPhase: 'IDLE',
  pendingThrow: null,
  pendingResolution: null,
  gamedayLog: [],
  customTargetCoords: null,
  isStrategyMenuOpen: false,
  isTeamSelectionOpen: false,
  availableTeams: [],
  teamsById: {},
  teamStrategiesByKey: {},
  selectedHomeTeamId: null,
  selectedAwayTeamId: null,
  isSettingsMenuOpen: false,
  isRotationDialogOpen: false,
  isPitchFeedOpen: false,
  isTrajectoryOpen: false,
  isPlayerCardModalOpen: false,
  isBattedBallPaused: false,
  showDebugZones: false,
  selectedPitchName: '',
  selectedTargetZone: STRIKE_ZONES.HEART,
  isLineupDialogOpen: false,
  activeSeed: null,
  controlMode: 'PITCHING',
  battingDrill: null,
  isBattingDrillOpen: false,
  practiceSaved: null,
  loadingState: 'idle',
  isPitching: false,
  errorMessage: null,
  errorEnvelope: null,
  pitcherStamina: {},
  pitcherConfidence: {},
  pitcherConsecutiveMisses: {},
  pitcherPitchRatings: {},
};

export const useGameStore = create<GameUiState & GameActions>((set, get) => ({
  ...initialState,

  // ─── Lifecycle ─────────────────────────────────────────────────────────────

  async loadInitialState() {
    set({ loadingState: 'loading', errorMessage: null, errorEnvelope: null });
    try {
      if (get().battingDrill?.active) {
        await api.endPractice();
      }
      const [response, teamsResponse] = await Promise.all([
        api.getState(),
        api.getTeams(true),
      ]);
      const teams = teamsResponse.teams ?? [];
      const { teamsById, teamStrategiesByKey } = indexTeamsAndStrategies(teams);
      mergeGameStrategies(teamStrategiesByKey, response.game?.team_strategies);
      set((s) => ({
        initialResponse: response,
        gameState: ensureStrategyIntent(response.game) as GameState | null,
        lineups: response.lineups,
        rotations: response.rotations,
        availableTeams: teams,
        teamsById,
        teamStrategiesByKey,
        selectedHomeTeamId: s.selectedHomeTeamId ?? (teams[0]?.id ?? null),
        selectedAwayTeamId: s.selectedAwayTeamId ?? (teams[1]?.id ?? null),
        loadingState: 'success',
        pitchFeed: [],
        currentAtBatPitches: [],
        lastPitchEndedAtBat: false,
        latestPitch: null,
        pitchPhase: 'IDLE',
        pendingThrow: null,
        pendingResolution: null,
        gamedayLog: [],
        activeSeed: null,
        controlMode: 'PITCHING',
        battingDrill: null,
        isBattingDrillOpen: false,
        practiceSaved: null,
        selectedPitchName: s.selectedPitchName,
        selectedTargetZone: s.selectedTargetZone || STRIKE_ZONES.HEART,
        pitcherStamina: {},
        pitcherConfidence: {},
        pitcherConsecutiveMisses: {},
        pitcherPitchRatings: {},
      }));
    } catch (err: unknown) {
      const { message, envelope } = parseError(err);
      set({ loadingState: 'error', errorMessage: message, errorEnvelope: envelope });
    }
  },

  async startNewGame(homeTeamId?: number, awayTeamId?: number) {
    inFlightResolve = null;
    set({ loadingState: 'loading', errorMessage: null, errorEnvelope: null });
    try {
      const homeId = homeTeamId ?? get().selectedHomeTeamId ?? 1;
      const awayId = awayTeamId ?? get().selectedAwayTeamId ?? 2;
      const state = await api.startGame(homeId, awayId);
      const existingTeams = get().availableTeams;
      const [response, teamsResponse] = await Promise.all([
        api.getState(),
        existingTeams.length > 0
          ? Promise.resolve({ status: 'ok', teams: existingTeams, count: existingTeams.length })
          : api.getTeams(true),
      ]);
      const teams = teamsResponse.teams ?? existingTeams;
      const hydratedGame = ensureStrategyIntent(response.game ?? state) as GameState;
      const { teamsById, teamStrategiesByKey } = indexTeamsAndStrategies(teams);
      mergeGameStrategies(teamStrategiesByKey, hydratedGame.team_strategies);
      set((s) => ({
        initialResponse: response,
        gameState: hydratedGame,
        lineups: response.lineups,
        rotations: response.rotations,
        availableTeams: teams,
        teamsById,
        teamStrategiesByKey,
        pitchFeed: [],
        currentAtBatPitches: [],
        lastPitchEndedAtBat: false,
        latestPitch: null,
        pitchPhase: 'IDLE',
        pendingThrow: null,
        pendingResolution: null,
        gamedayLog: [],
        activeSeed: null,
        controlMode: 'PITCHING',
        battingDrill: null,
        isBattingDrillOpen: false,
        isTeamSelectionOpen: false,
        practiceSaved: null,
        loadingState: 'success',
        selectedPitchName: '',
        selectedTargetZone: STRIKE_ZONES.HEART,
        pitcherStamina: {},
        pitcherConfidence: {},
        pitcherConsecutiveMisses: {},
        pitcherPitchRatings: {},
      }));
    } catch (err: unknown) {
      const { message, envelope } = parseError(err);
      set({ loadingState: 'error', errorMessage: message, errorEnvelope: envelope });
    }
  },

  toggleTeamSelection(open?: boolean) {
    const nextState = open !== undefined ? open : !get().isTeamSelectionOpen;
    set({ isTeamSelectionOpen: nextState });
    if (nextState && get().availableTeams.length === 0) {
      get().loadAvailableTeams();
    }
  },

  setSelectedHomeTeamId(id: number) {
    set({ selectedHomeTeamId: id });
  },

  setSelectedAwayTeamId(id: number) {
    set({ selectedAwayTeamId: id });
  },

  async loadAvailableTeams() {
    try {
      const res = await api.getTeamSelection();
      const { teamsById, teamStrategiesByKey } = indexTeamsAndStrategies(res.teams);
      mergeGameStrategies(teamStrategiesByKey, get().gameState?.team_strategies);
      set({
        availableTeams: res.teams,
        teamsById,
        teamStrategiesByKey,
        selectedHomeTeamId: get().selectedHomeTeamId ?? (res.teams[0]?.id ?? 1),
        selectedAwayTeamId: get().selectedAwayTeamId ?? (res.teams[1]?.id ?? 2),
      });
    } catch {
      try {
        const fallback = await api.getTeams(true);
        const { teamsById, teamStrategiesByKey } = indexTeamsAndStrategies(fallback.teams);
        mergeGameStrategies(teamStrategiesByKey, get().gameState?.team_strategies);
        set({
          availableTeams: fallback.teams,
          teamsById,
          teamStrategiesByKey,
          selectedHomeTeamId: get().selectedHomeTeamId ?? (fallback.teams[0]?.id ?? 1),
          selectedAwayTeamId: get().selectedAwayTeamId ?? (fallback.teams[1]?.id ?? 2),
        });
      } catch (err: unknown) {
        const { message, envelope } = parseError(err);
        set({ errorMessage: message, errorEnvelope: envelope });
      }
    }
  },

  async resetGame() {
    inFlightResolve = null;
    set({ isPitching: true, errorMessage: null, errorEnvelope: null });
    try {
      const response = await api.reset();
      set((s) => ({
        initialResponse: response,
        gameState: ensureStrategyIntent(response.game) as GameState | null,
        lineups: response.lineups,
        rotations: response.rotations,
        pitchFeed: [],
        currentAtBatPitches: [],
        lastPitchEndedAtBat: false,
        latestPitch: null,
        pitchPhase: 'IDLE',
        pendingThrow: null,
        pendingResolution: null,
        gamedayLog: [],
        customTargetCoords: null,
        activeSeed: null,
        controlMode: 'PITCHING',
        battingDrill: null,
        isBattingDrillOpen: false,
        practiceSaved: null,
        isPitching: false,
        selectedPitchName: '',
        selectedTargetZone: STRIKE_ZONES.HEART,
        pitcherStamina: {},
        pitcherConfidence: {},
        pitcherConsecutiveMisses: {},
        pitcherPitchRatings: {},
      }));
    } catch (err: unknown) {
      const { message, envelope } = parseError(err);
      set({ isPitching: false, errorMessage: message, errorEnvelope: envelope });
    }
  },

  async loadSeed(seed: number) {
    const { isPitching, pitchPhase, controlMode } = get();
    if (isPitching || pitchPhase !== 'IDLE' || controlMode !== 'PITCHING') return;
    if (!Number.isInteger(seed) || seed < 0 || seed > 0xFFFFFFFF) {
      set({ errorMessage: 'Seed must be an integer between 0 and 4294967295' });
      return;
    }

    inFlightResolve = null;
    set({ isPitching: true, errorMessage: null, errorEnvelope: null });
    try {
      const response = await api.reset(seed);
      set(seededGamePatch(response, seed));
    } catch (err: unknown) {
      const { message, envelope } = parseError(err);
      set({ isPitching: false, errorMessage: message, errorEnvelope: envelope });
    }
  },

  setControlMode(mode: ControlMode) {
    const { controlMode, isPitching, pitchPhase, battingDrill } = get();
    if (mode === 'PITCHING') {
      if (battingDrill?.active) {
        void get().endBattingDrill();
        return;
      }
      if (controlMode === 'PITCHING') return;
      if (isPitching || pitchPhase !== 'IDLE') return;
      set({ controlMode: 'PITCHING', customTargetCoords: null });
      return;
    }

    // Entering batting practice always opens the drill setup; the mode only
    // changes after a playlist is started.
    if (isPitching || pitchPhase !== 'IDLE') return;
    set({ isBattingDrillOpen: true });
  },

  setBattingDrillOpen(open: boolean) {
    if (open) {
      get().pauseBattingDrill();
      set({ isBattingDrillOpen: true });
      return;
    }
    set({ isBattingDrillOpen: false });
  },

  pauseBattingDrill() {
    const drill = get().battingDrill;
    if (!drill || !drill.playing) return;
    set({ battingDrill: { ...drill, playing: false } });
  },

  resumeBattingDrill() {
    const drill = get().battingDrill;
    if (!drill || !drill.active || drill.playing) return;
    set({ battingDrill: { ...drill, playing: true } });
  },

  updateBattingDrill(entries, options) {
    const drill = get().battingDrill;
    if (!drill?.active || entries.length === 0) return;
    const nextEntries = entries.map((entry) => ({ ...entry }));
    set({
      battingDrill: {
        ...drill,
        entries: nextEntries,
        index: 0,
        loop: options?.loop ?? drill.loop,
        intervalMs: options?.intervalMs ?? drill.intervalMs,
      },
      selectedPitchName: nextEntries[0].pitchName,
      selectedTargetZone: nextEntries[0].targetZone ?? STRIKE_ZONES.HEART,
    });
  },

  async startBattingDrill(entries, options) {
    const { isPitching, pitchPhase, battingDrill } = get();
    if (isPitching || pitchPhase !== 'IDLE' || battingDrill?.active) return;
    if (entries.length === 0) {
      set({ errorMessage: 'Add at least one pitch to the drill.' });
      return;
    }

    set({ isPitching: true, errorMessage: null, errorEnvelope: null });
    try {
      const response = await api.startPractice();
      const drillEntries = entries.map((entry) => ({ ...entry }));
      const first = drillEntries[0];

      set((s) => ({
        initialResponse: response,
        gameState: ensureStrategyIntent(response.game) as GameState,
        lineups: response.lineups,
        rotations: response.rotations,
        controlMode: 'BATTING',
        isBattingDrillOpen: false,
        battingDrill: {
          active: true,
          playing: true,
          entries: drillEntries,
          index: 0,
          pitchesThrown: 0,
          loop: options?.loop ?? true,
          intervalMs: options?.intervalMs ?? 2500,
        },
        practiceSaved: {
          pitchFeed: s.pitchFeed,
          gamedayLog: s.gamedayLog,
          currentAtBatPitches: s.currentAtBatPitches,
          latestPitch: s.latestPitch,
          lastPitchEndedAtBat: s.lastPitchEndedAtBat,
        },
        pitchFeed: [],
        currentAtBatPitches: [],
        lastPitchEndedAtBat: false,
        latestPitch: null,
        pitchPhase: 'IDLE',
        pendingThrow: null,
        pendingResolution: null,
        gamedayLog: [],
        customTargetCoords: null,
        selectedPitchName: first.pitchName ?? '',
        selectedTargetZone: first.targetZone ?? STRIKE_ZONES.HEART,
        isPitching: false,
      }));
    } catch (err: unknown) {
      const { message, envelope } = parseError(err);
      set({
        isPitching: false,
        errorMessage: message,
        errorEnvelope: envelope,
      });
    }
  },

  async endBattingDrill() {
    const drill = get().battingDrill;
    if (!drill?.active) {
      set({
        controlMode: 'PITCHING',
        isBattingDrillOpen: false,
        battingDrill: null,
        practiceSaved: null,
      });
      return;
    }

    set({ isPitching: true, errorMessage: null, errorEnvelope: null });
    try {
      const response = await api.endPractice();
      const saved = get().practiceSaved;
      set({
        initialResponse: response,
        gameState: ensureStrategyIntent(response.game) as GameState,
        lineups: response.lineups,
        rotations: response.rotations,
        controlMode: 'PITCHING',
        battingDrill: null,
        isBattingDrillOpen: false,
        practiceSaved: null,
        pitchPhase: 'IDLE',
        pendingThrow: null,
        pendingResolution: null,
        latestPitch: saved?.latestPitch ?? null,
        pitchFeed: saved?.pitchFeed ?? [],
        currentAtBatPitches: saved?.currentAtBatPitches ?? [],
        lastPitchEndedAtBat: saved?.lastPitchEndedAtBat ?? false,
        gamedayLog: saved?.gamedayLog ?? [],
        customTargetCoords: null,
        isPitching: false,
      });
    } catch (err: unknown) {
      const { message, envelope } = parseError(err);
      const current = get().battingDrill;
      set({
        isPitching: false,
        errorMessage: message,
        errorEnvelope: envelope,
        ...(current ? { battingDrill: { ...current, playing: false } } : {}),
      });
    }
  },

  async throwDrillPitch() {
    const { battingDrill, isPitching, pitchPhase, gameState } = get();
    if (gameState?.game_over) return;
    if (!battingDrill?.active || !battingDrill.playing) return;
    if (isPitching || pitchPhase !== 'IDLE') return;
    const entries = battingDrill.entries;
    if (entries.length === 0) return;

    const entry = entries[battingDrill.index] ?? entries[0];
    const isLast = battingDrill.index >= entries.length - 1;
    const nextIndex = battingDrill.loop
      ? (battingDrill.index + 1) % entries.length
      : Math.min(battingDrill.index + 1, entries.length - 1);
    const nextPlaying = battingDrill.loop || !isLast;

    inFlightResolve = null;
    set({
      isPitching: true,
      errorMessage: null,
      errorEnvelope: null,
      battingDrill: {
        ...battingDrill,
        index: nextIndex,
        pitchesThrown: battingDrill.pitchesThrown + 1,
        playing: nextPlaying,
      },
      selectedPitchName: entry.pitchName,
      selectedTargetZone: entry.targetZone ?? STRIKE_ZONES.HEART,
    });

    try {
      const response = await api.practiceThrowPitch(entry);
      if (!get().battingDrill?.active) return;
      set({
        pendingThrow: response,
        pitchPhase: 'IN_FLIGHT',
        isPitching: false,
      });
    } catch (err: unknown) {
      const { message, envelope } = parseError(err);
      const current = get().battingDrill;
      set({
        isPitching: false,
        errorMessage: message,
        errorEnvelope: envelope,
        ...(current ? { battingDrill: { ...current, playing: false } } : {}),
      });
    }
  },

  // ─── Gameplay ──────────────────────────────────────────────────────────────

  async throwPitch(timingTier?: TimingTier, timingLabel?: string, pitchEffectiveness?: number) {
    if (get().gameState?.game_over) return;
    if (get().battingDrill?.active) return;
    const {
      selectedPitchName,
      selectedTargetZone,
      customTargetCoords,
      isPitching,
      pitchPhase,
    } = get();
    if (isPitching || pitchPhase !== 'IDLE') return;
    inFlightResolve = null;
    set({
      isPitching: true,
      pitchPhase: 'IN_FLIGHT',
      pendingThrow: null,
      pendingResolution: null,
      errorMessage: null,
      errorEnvelope: null,
    });
    try {
      const result = await api.throwPitch(
        selectedPitchName || undefined,
        selectedTargetZone || undefined,
        customTargetCoords || undefined,
        timingTier,
        timingLabel,
        pitchEffectiveness,
      );
      // Publish only the delivery. No game state, feed, or log entry changes
      // until revealPitch().
      set({ pendingThrow: result });
    } catch (err: unknown) {
      const { message, envelope } = parseError(err);
      set({
        isPitching: false,
        pitchPhase: 'IDLE',
        pendingThrow: null,
        errorMessage: message,
        errorEnvelope: envelope,
      });
    }
  },

  async prefetchResolvePitch(options?: {
    batterDecision?: BatterDecision;
    batterApproach?: string;
    contact?: SwingContactReport;
    swingInput?: SwingInputPayload;
  }) {
    const { pendingThrow, pitchPhase, battingDrill, gameState } = get();
    if (!pendingThrow || pitchPhase !== 'IN_FLIGHT') return;
    const actionId = resolveActionIdForThrow(pendingThrow, gameState);
    if (inFlightResolve && inFlightResolve.actionId === actionId) {
      try {
        await inFlightResolve.promise;
      } catch {
        // Defer error handling to resolvePitch when the pitch completes
      }
      return;
    }
    const promise = executeResolveRequest(
      pendingThrow,
      gameState,
      Boolean(battingDrill?.active),
      actionId,
      options,
    );
    inFlightResolve = { actionId, promise };
    try {
      await promise;
    } catch {
      // Clear stale failure so resolvePitch retries or surfaces error cleanly
      if (inFlightResolve && inFlightResolve.actionId === actionId) {
        inFlightResolve = null;
      }
    }
  },

  async resolvePitch(options?: {
    batterDecision?: BatterDecision;
    batterApproach?: string;
    contact?: SwingContactReport;
    swingInput?: SwingInputPayload;
  }) {
    const { pendingThrow, pitchPhase, battingDrill, gameState } = get();
    if (!pendingThrow || pitchPhase !== 'IN_FLIGHT') return;
    set({ pitchPhase: 'RESOLVING', errorMessage: null, errorEnvelope: null });
    const actionId = resolveActionIdForThrow(pendingThrow, gameState);
    const pendingPrefetch =
      inFlightResolve && inFlightResolve.actionId === actionId
        ? inFlightResolve.promise
        : null;
    inFlightResolve = null;
    try {
      const result = await (
        pendingPrefetch ??
        executeResolveRequest(
          pendingThrow,
          gameState,
          Boolean(battingDrill?.active),
          actionId,
          options,
        )
      );
      if (result.phase === 'AWAITING_RUNNER_DECISIONS') {
        set({ pendingResolution: result, pitchPhase: 'AWAITING_RUNNER_DECISIONS' });
        return;
      }
      const cacheKey = playCacheKey(
        result.game_state?.rules_version,
        result.play_id ?? actionId,
      );
      playBundleCache.set(cacheKey, result);
      set({ pendingResolution: result, pitchPhase: 'REACTING' });
    } catch (err: unknown) {
      // The server may have committed before the response was lost. Keep the
      // last revealed state rather than guessing with a second resolve (which
      // would conflict). The next successful reveal reconciles the state.
      const { message, envelope } = parseError(err);
      set({
        isPitching: false,
        pitchPhase: 'IDLE',
        pendingThrow: null,
        pendingResolution: null,
        errorMessage: message,
        errorEnvelope: envelope,
      });
    }
  },

  revealPitch() {
    const { pendingResolution } = get();
    const pitch = pendingResolution?.pitch_details;
    const resolvedState = pendingResolution?.game_state;
    if (!pendingResolution || !pitch || !resolvedState) return;

    const packet = pitch.gameday_packet;
    // A 0-0 count after a pitch means the at-bat ended (new batter up).
    const atBatEnded =
      resolvedState.balls === 0 &&
      resolvedState.strikes === 0;

    const pitcherId =
      resolvedState.current_pitcher?.id ??
      get().gameState?.current_pitcher?.id ??
      0;
    const pitchName = pitch.pitch_name;
    const pitchResult = pitch.pitch_result;

    // Stamina calculation: decrements slowly on every pitch no matter what
    const currentStamina = get().pitcherStamina[pitcherId] ?? 100;
    const baseStaminaRating =
      resolvedState.current_pitcher?.stamina ??
      get().gameState?.current_pitcher?.stamina ??
      80;
    const staminaDrop = Math.max(0.75, Math.min(1.5, 100 / Math.max(65, baseStaminaRating)));
    const newStamina = Math.max(0, Math.min(100, Math.round((currentStamina - staminaDrop) * 10) / 10));

    // Confidence & consecutive miss calculations
    const prevPitcherMisses = get().pitcherConsecutiveMisses[pitcherId] ?? {};
    const currentMissStreak = prevPitcherMisses[pitchName] ?? 0;
    const isWalk = atBatEnded && pitchResult === 'BALL';

    const { primaryDelta, newMissStreak } = calculateConfidenceDelta(
      pitchResult,
      currentMissStreak,
      isWalk,
    );

    const updatedMisses = {
      ...prevPitcherMisses,
      [pitchName]: newMissStreak,
    };

    const arsenal =
      resolvedState.current_pitcher?.arsenal ??
      get().gameState?.current_pitcher?.arsenal ??
      [];
    const allPitchNames = arsenal.map((p) => p.name);

    const prevConfMap = get().pitcherConfidence[pitcherId] ?? {};
    const newConfMap = applyHolisticConfidenceUpdate(
      prevConfMap,
      allPitchNames,
      pitchName,
      primaryDelta,
    );

    const pitcherControl =
      resolvedState.current_pitcher?.control ??
      get().gameState?.current_pitcher?.control ??
      75;
    const prevRatingMap = get().pitcherPitchRatings[pitcherId] ?? {};
    const arsenalItem = arsenal.find((p) => p.name === pitchName);
    const currentRating: PitchRatingState = arsenalItem
      ? resolvePitchRatingState(arsenalItem, prevRatingMap[pitchName], pitcherControl)
      : (prevRatingMap[pitchName] ?? { starQuarters: 16, barPct: 80 });
    const ratingConfidence =
      prevConfMap[pitchName] ?? prevConfMap['overall'] ?? 50;
    const isStrikeout = isStrikeoutPitchResult(atBatEnded, pitchResult);
    const barDelta = calculateStarBarDelta(pitchResult, {
      currentStaminaPct: currentStamina,
      pitchConfidence: ratingConfidence,
      isStrikeout,
    });
    const updatedRating = applyStarBarDelta(currentRating, barDelta);
    const updatedRatingMap = {
      ...prevRatingMap,
      [pitchName]: updatedRating,
    };

    set((s) => ({
      gameState: ensureStrategyIntent(resolvedState) as GameState,
      latestPitch: pitch,
      // Keep the pitch that ended the at-bat visible; the next at-bat's first
      // pitch starts a fresh list.
      currentAtBatPitches: s.lastPitchEndedAtBat
        ? [pitch]
        : [...s.currentAtBatPitches, pitch],
      lastPitchEndedAtBat: atBatEnded,
      pitchFeed: [pitch, ...s.pitchFeed].slice(0, 25),
      gamedayLog: packet ? [packet, ...s.gamedayLog].slice(0, 100) : s.gamedayLog,
      pitchPhase: 'IDLE',
      pendingThrow: null,
      pendingResolution: null,
      isPitching: false,
      selectedPitchName: '',
      pitcherStamina: {
        ...s.pitcherStamina,
        [pitcherId]: newStamina,
      },
      pitcherConfidence: {
        ...s.pitcherConfidence,
        [pitcherId]: newConfMap,
      },
      pitcherConsecutiveMisses: {
        ...s.pitcherConsecutiveMisses,
        [pitcherId]: updatedMisses,
      },
      pitcherPitchRatings: {
        ...s.pitcherPitchRatings,
        [pitcherId]: updatedRatingMap,
      },
    }));
  },

  beginBattedBall() {
    const { pitchPhase, pendingResolution } = get();
    if (pitchPhase !== 'REACTING') return;
    if (!pendingResolution?.pitch_details?.batted_ball) return;
    set({ pitchPhase: 'BATTED_BALL' });
  },

  completeBattedBall() {
    const { pitchPhase, pendingResolution } = get();
    if (pitchPhase !== 'BATTED_BALL') return;
    if (!pendingResolution) {
      set({ pitchPhase: 'IDLE', isPitching: false });
      return;
    }
    get().revealPitch();
  },

  clearPendingPitch() {
    inFlightResolve = null;
    set({
      pitchPhase: 'IDLE',
      pendingThrow: null,
      pendingResolution: null,
      isPitching: false,
    });
  },

  async submitRunnerDecisions(decisions: Record<string, RunnerDecisionIntent>) {
    const { pendingThrow, pendingResolution, pitchPhase } = get();
    if (!pendingThrow || !pendingResolution || pitchPhase !== 'AWAITING_RUNNER_DECISIONS') {
      return;
    }
    set({ errorMessage: null, errorEnvelope: null });
    const actionId =
      `runners-${pendingResolution.play_id ?? pendingThrow.throw_id ?? pendingThrow.game_state?.state_revision ?? 0}`;
    const clientState =
      pendingResolution.game_state ?? pendingThrow.game_state ?? get().gameState;
    try {
      const result = await runIdempotentRequest(async () =>
        api.resolveRunnerDecisions(decisions, {
          actionId,
          preferPatch: true,
          clientState,
        }),
      );
      if (result.phase === 'AWAITING_RUNNER_DECISIONS') {
        set({ pendingResolution: result, pitchPhase: 'AWAITING_RUNNER_DECISIONS' });
        return;
      }
      const cacheKey = playCacheKey(
        result.game_state?.rules_version,
        result.play_id ?? actionId,
      );
      playBundleCache.set(cacheKey, result);
      set({
        pendingResolution: result,
        pitchPhase: 'REACTING',
        errorMessage: null,
        errorEnvelope: null,
      });
    } catch (err: unknown) {
      const { message, envelope } = parseError(err);
      set({
        isPitching: false,
        errorMessage: message,
        errorEnvelope: envelope,
      });
    }
  },

  async setBaserunningControl(team: 'home' | 'away', mode: BaserunningControlMode) {
    const { isPitching, pitchPhase, gameState } = get();
    if (isPitching || pitchPhase !== 'IDLE') return;
    try {
      const response = await api.setBaserunningControl(team, mode);
      const nextGame = ensureStrategyIntent(response.game ?? response.game_state ?? null);
      set({
        gameState: (nextGame ?? gameState) as GameState | null,
        initialResponse: response,
        errorMessage: null,
        errorEnvelope: null,
      });
    } catch (err: unknown) {
      const { message, envelope } = parseError(err);
      set({ errorMessage: message, errorEnvelope: envelope });
    }
  },

  async simAtBat() {
    const { isPitching, pitchPhase, controlMode, gameState } = get();
    if (gameState?.game_over) return;
    if (isPitching || pitchPhase !== 'IDLE') return;
    if (controlMode !== 'PITCHING') return;
    set({ isPitching: true, errorMessage: null, errorEnvelope: null });
    try {
      const result = await api.simAtBat();
      const packet = result.pitch_details.gameday_packet;
      const atBatEnded =
        result.game_state.balls === 0 && result.game_state.strikes === 0;

      const pitcherId =
        result.game_state.current_pitcher?.id ??
        get().gameState?.current_pitcher?.id ??
        0;
      const pitchName = result.pitch_details.pitch_name;
      const pitchResult = result.pitch_details.pitch_result;
      const currentStamina = get().pitcherStamina[pitcherId] ?? 100;
      const newStamina = Math.max(0, Math.min(100, Math.round((currentStamina - 3.8) * 10) / 10));

      const prevPitcherMisses = get().pitcherConsecutiveMisses[pitcherId] ?? {};
      const currentMissStreak = prevPitcherMisses[pitchName] ?? 0;
      const isWalk = atBatEnded && pitchResult === 'BALL';

      const { primaryDelta, newMissStreak } = calculateConfidenceDelta(
        pitchResult,
        currentMissStreak,
        isWalk,
      );

      const updatedMisses = {
        ...prevPitcherMisses,
        [pitchName]: newMissStreak,
      };

      const arsenal =
        result.game_state.current_pitcher?.arsenal ??
        get().gameState?.current_pitcher?.arsenal ??
        [];
      const allPitchNames = arsenal.map((p) => p.name);

      const prevConfMap = get().pitcherConfidence[pitcherId] ?? {};
      const newConfMap = applyHolisticConfidenceUpdate(
        prevConfMap,
        allPitchNames,
        pitchName,
        primaryDelta,
      );

      const pitcherControl =
        result.game_state.current_pitcher?.control ??
        get().gameState?.current_pitcher?.control ??
        75;
      const prevRatingMap = get().pitcherPitchRatings[pitcherId] ?? {};
      const arsenalItem = arsenal.find((p) => p.name === pitchName);
      const currentRating: PitchRatingState = arsenalItem
        ? resolvePitchRatingState(arsenalItem, prevRatingMap[pitchName], pitcherControl)
        : (prevRatingMap[pitchName] ?? { starQuarters: 16, barPct: 80 });
      const ratingConfidence =
        prevConfMap[pitchName] ?? prevConfMap['overall'] ?? 50;
      const isStrikeout = isStrikeoutPitchResult(atBatEnded, pitchResult);
      const barDelta = calculateStarBarDelta(pitchResult, {
        currentStaminaPct: currentStamina,
        pitchConfidence: ratingConfidence,
        isStrikeout,
      });
      const updatedRating = applyStarBarDelta(currentRating, barDelta);
      const updatedRatingMap = {
        ...prevRatingMap,
        [pitchName]: updatedRating,
      };

      set((s) => ({
        gameState: ensureStrategyIntent(result.game_state) as GameState,
        latestPitch: result.pitch_details,
        currentAtBatPitches: s.lastPitchEndedAtBat
          ? [result.pitch_details]
          : [...s.currentAtBatPitches, result.pitch_details],
        lastPitchEndedAtBat: atBatEnded,
        pitchFeed: [result.pitch_details, ...s.pitchFeed].slice(0, 25),
        gamedayLog: packet ? [packet, ...s.gamedayLog].slice(0, 100) : s.gamedayLog,
        isPitching: false,
        selectedPitchName: '',
        pitcherStamina: { ...s.pitcherStamina, [pitcherId]: newStamina },
        pitcherConfidence: { ...s.pitcherConfidence, [pitcherId]: newConfMap },
        pitcherConsecutiveMisses: { ...s.pitcherConsecutiveMisses, [pitcherId]: updatedMisses },
        pitcherPitchRatings: {
          ...s.pitcherPitchRatings,
          [pitcherId]: updatedRatingMap,
        },
      }));
    } catch (err: unknown) {
      const { message, envelope } = parseError(err);
      set({ isPitching: false, errorMessage: message, errorEnvelope: envelope });
    }
  },

  async swapLineup(teamId: number, pos1: number, pos2: number) {
    set({ isPitching: true });
    try {
      await api.swapLineup(teamId, pos1, pos2);
      set((s) => ({
        isPitching: false,
        lineups: s.lineups.map((tl) => {
          if (tl.team_id !== teamId) return tl;
          const newLineup = [...tl.lineup];
          const i1 = newLineup.findIndex((p) => p.batting_order === pos1);
          const i2 = newLineup.findIndex((p) => p.batting_order === pos2);
          if (i1 >= 0 && i2 >= 0) {
            const tmp = newLineup[i1];
            newLineup[i1] = { ...newLineup[i2], batting_order: newLineup[i1].batting_order };
            newLineup[i2] = { ...tmp, batting_order: newLineup[i2].batting_order };
          }
          return { ...tl, lineup: newLineup };
        }),
      }));
    } catch (err: unknown) {
      const { message, envelope } = parseError(err);
      set({ isPitching: false, errorMessage: message, errorEnvelope: envelope });
    }
  },

  async swapRotation(teamId: number, pos1: number, pos2: number) {
    set({ isPitching: true });
    try {
      await api.swapRotation(teamId, pos1, pos2);
      set((s) => ({
        isPitching: false,
        rotations: s.rotations.map((tr) => {
          if (tr.team_id !== teamId) return tr;
          const newStarters = [...tr.starters];
          const i1 = pos1 - 1;
          const i2 = pos2 - 1;
          if (i1 >= 0 && i1 < newStarters.length && i2 >= 0 && i2 < newStarters.length) {
            const tmp = newStarters[i1];
            newStarters[i1] = newStarters[i2];
            newStarters[i2] = tmp;
          }
          return { ...tr, starters: newStarters };
        }),
      }));
    } catch (err: unknown) {
      const { message, envelope } = parseError(err);
      set({ isPitching: false, errorMessage: message, errorEnvelope: envelope });
    }
  },

  // ─── Settings & Modals ──────────────────────────────────────────────────────

  toggleSettingsMenu(open?: boolean) {
    set((s) => ({ isSettingsMenuOpen: open !== undefined ? open : !s.isSettingsMenuOpen }));
  },

  togglePitchFeed(open?: boolean) {
    set((s) => ({ isPitchFeedOpen: open !== undefined ? open : !s.isPitchFeedOpen }));
  },

  toggleTrajectory(open?: boolean) {
    set((s) => ({ isTrajectoryOpen: open !== undefined ? open : !s.isTrajectoryOpen }));
  },

  toggleStrategyMenu(open?: boolean) {
    set((s) => ({ isStrategyMenuOpen: open !== undefined ? open : !s.isStrategyMenuOpen }));
  },

  togglePlayerCardModal(open?: boolean) {
    set((s) => {
      const targetState = open !== undefined ? open : !s.isPlayerCardModalOpen;
      if (targetState) {
        return {
          isPlayerCardModalOpen: true,
          isSettingsMenuOpen: false,
          isStrategyMenuOpen: false,
          isPitchFeedOpen: false,
          isTrajectoryOpen: false,
        };
      }
      return { isPlayerCardModalOpen: false };
    });
  },

  setBattedBallPaused(paused: boolean) {
    set({ isBattedBallPaused: paused });
  },

  toggleBattedBallPaused() {
    set((s) => ({ isBattedBallPaused: !s.isBattedBallPaused }));
  },
  toggleDebugZones() {
    set((s) => ({ showDebugZones: !s.showDebugZones }));
  },

  setCustomTarget(coords: { x: number; z: number } | null) {
    set({ customTargetCoords: coords });
  },

  // ─── UI mutations ──────────────────────────────────────────────────────────

  setSelectedPitchName(pitchName: string) {
    set({ selectedPitchName: pitchName });
  },

  setSelectedTargetZone(zone: string) {
    set({ selectedTargetZone: zone, customTargetCoords: null });
  },

  setGloveTarget(x: number, z: number) {
    // Keep the zone label in the same category as the target. A glove just
    // outside a corner is a ball; it should not inherit the nearest inner
    // corner's strike label.
    const game = get().gameState;
    const batter = game?.current_batter;
    const szBot = batter?.sz_bot;
    const szTop = batter?.sz_top;
    const batterSide = resolveBatterSide(
      batter?.handedness,
      game?.current_pitcher?.throws,
    );
    const candidates = isRulebookStrike(x, z, szBot, szTop) ? INNER_ZONES : CHASE_ZONES;
    let best: string = candidates[0];
    let bestDist = Number.POSITIVE_INFINITY;
    for (const name of candidates) {
      const center = getZoneNominalTarget(name, szBot, szTop, batterSide);
      const dx = x - center.x;
      const dz = z - center.z;
      const dist = dx * dx + dz * dz;
      if (dist < bestDist) {
        bestDist = dist;
        best = name;
      }
    }
    set({ customTargetCoords: { x, z }, selectedTargetZone: best });
  },

  setLineupDialogOpen(open: boolean) {
    set({ isLineupDialogOpen: open });
  },

  setRotationDialogOpen(open: boolean) {
    set({ isRotationDialogOpen: open });
  },

  clearError() {
    set({ errorMessage: null, errorEnvelope: null });
  },
}));

// ─── Helpers ──────────────────────────────────────────────────────────────────

function parseError(err: unknown): { message: string; envelope: ApiErrorResponse | null } {
  if (err instanceof BaseballApiError) {
    return {
      message: `[${err.errorResponse.error_code}] ${err.errorResponse.message}`,
      envelope: err.errorResponse,
    };
  }
  if (err instanceof Error) {
    return { message: err.message, envelope: null };
  }
  return { message: String(err), envelope: null };
}
