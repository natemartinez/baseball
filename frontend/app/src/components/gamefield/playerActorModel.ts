import type {
  Bases,
  BaserunningEventTelemetry,
  BaserunningTelemetry,
  BatterInfo,
  GameState,
  PlayerSummary,
} from '../../types/api';
import {
  buildRunnerPath,
  forwardBaseLegs,
  normalizeBaseId,
  type BaseId,
  type RunnerPath,
} from './baserunningPath';

export const MAX_OFFENSIVE_ACTORS = 4;
export const OFFENSIVE_ACTOR_SLOTS = [0, 1, 2, 3] as const;

export type PlayerActorRole = 'BATTER' | 'RUNNER' | 'INACTIVE';
export type PlayerActorSide = 'L' | 'R' | null;
export type PlayerActorPostMotion = 'ACTIVE' | 'INACTIVE' | 'HOLD';

export interface PlayerActorMotion {
  startBase: BaseId;
  endBase: BaseId;
  reason: string;
  safe: boolean;
  loop: boolean;
  postMotionRole: PlayerActorPostMotion;
}

export interface PlayerActor {
  slot: number;
  playerId: number | string | null;
  name: string;
  jerseyNumber: number | null;
  team: string | null;
  /** Player speed rating (0-100), carried from the Player/Baserunner snapshot. */
  speed: number | null;
  role: PlayerActorRole;
  base: BaseId | null;
  batterSide: PlayerActorSide;
  motion: PlayerActorMotion | null;
  path: RunnerPath | null;
}

export interface PlayerActorInput {
  gameState?: GameState | null;
  currentBatter?: BatterInfo | PlayerSummary | null;
  previousBatter?: BatterInfo | PlayerSummary | null;
  previousBases?: Bases | null;
  baserunning?: BaserunningTelemetry | null;
  pitchResult?: string | null;
  phase?: string | null;
  stateRevision?: number | null;
}

export const FAIR_BATTED_BALL_IN_PLAY_RESULTS = new Set([
  'SINGLE',
  'DOUBLE',
  'TRIPLE',
  'HOME_RUN',
  'ERROR',
  'FIELDERS_CHOICE',
  'DOUBLE_PLAY',
  'IN_PLAY_OUT',
]);

export const NON_RUNNER_PITCH_RESULTS = new Set([
  'FOUL',
  'CALLED_STRIKE',
  'SWINGING_STRIKE',
  'STRIKE',
  'BALL',
  'TAKE',
]);

const BASE_FIELD_NAMES: Array<['first' | 'second' | 'third', BaseId]> = [
  ['first', 'FIRST'],
  ['second', 'SECOND'],
  ['third', 'THIRD'],
];

const ACTIVE_PLAY_PHASES = new Set([
  'RESOLVING',
  'REACTING',
  'BATTED_BALL',
  'AWAITING_REACTION',
  'RESOLVED',
]);

function idleActor(slot: number): PlayerActor {
  return {
    slot,
    playerId: null,
    name: '',
    jerseyNumber: null,
    team: null,
    speed: null,
    role: 'INACTIVE',
    base: null,
    batterSide: null,
    motion: null,
    path: null,
  };
}

export function createEmptyPlayerActors(): PlayerActor[] {
  return OFFENSIVE_ACTOR_SLOTS.map((slot) => idleActor(slot));
}

function normalizeId(value: number | string | null | undefined): string | null {
  if (value === null || value === undefined) return null;
  const text = String(value).trim();
  return text.length > 0 ? text : null;
}

function actorKeyFromPlayer(
  playerId: number | string | null | undefined,
  name?: string | null,
  fallback?: string,
): string {
  const id = normalizeId(playerId);
  if (id !== null) return `id:${id}`;
  const trimmed = String(name ?? '').trim().toLowerCase();
  if (trimmed) return `name:${trimmed}`;
  return fallback ? `slot:${fallback}` : 'name:unknown';
}

function actorKey(actor: PlayerActor): string {
  return actorKeyFromPlayer(actor.playerId, actor.name, String(actor.slot));
}

function eventMatchesActor(event: BaserunningEventTelemetry, actor: PlayerActor): boolean {
  const eventId = normalizeId(event.runner_id);
  if (eventId === null) return false;
  const actorId = normalizeId(actor.playerId);
  if (actorId !== null) return eventId === actorId;
  return eventId === String(actor.name || '').trim().toLowerCase();
}

function compactHasId(list: Array<{ id: number | string | null }> | null | undefined, actor: PlayerActor): boolean {
  if (!Array.isArray(list)) return false;
  const actorId = normalizeId(actor.playerId);
  if (actorId === null) return false;
  return list.some((item) => normalizeId(item?.id) === actorId);
}

function baseSideFromBatter(batter: BatterInfo | PlayerSummary | null | undefined): PlayerActorSide {
  const handedness = (batter as BatterInfo | null | undefined)?.handedness;
  if (handedness === 'L') return 'L';
  if (handedness === 'R' || handedness === 'S') return 'R';
  return 'R';
}

function normalizeSpeed(value: unknown): number | null {
  if (value === null || value === undefined || value === '') return null;
  const numeric = Number(value);
  if (!Number.isFinite(numeric)) return null;
  return Math.max(0, Math.min(100, numeric));
}

function playerSpeed(player: { speed?: number } | null | undefined): number | null {
  return normalizeSpeed(player?.speed);
}

function findBaseForPlayer(
  bases: Bases | null | undefined,
  playerId: number | string | null,
): BaseId | null {
  if (!bases) return null;
  const id = normalizeId(playerId);
  if (id === null) return null;
  for (const [field, base] of BASE_FIELD_NAMES) {
    const runner = bases[field] as PlayerSummary | null | undefined;
    if (runner && normalizeId(runner.id) === id) return base;
  }
  return null;
}

function nextBase(base: BaseId): BaseId {
  const legs = forwardBaseLegs(base, base, false);
  void legs;
  if (base === 'HOME') return 'FIRST';
  if (base === 'FIRST') return 'SECOND';
  if (base === 'SECOND') return 'THIRD';
  return 'HOME';
}

function makeActorFromPlayer(
  slot: number,
  player: { id?: number | string | null; name?: string | null; jersey_number?: number | null; team?: string | null; speed?: number } | null | undefined,
  role: PlayerActorRole,
  base: BaseId | null,
  batterSide: PlayerActorSide = null,
): PlayerActor {
  return {
    slot,
    playerId: player?.id ?? null,
    name: String(player?.name ?? ''),
    jerseyNumber: player?.jersey_number ?? null,
    team: player?.team ?? null,
    speed: playerSpeed(player),
    role,
    base,
    batterSide,
    motion: null,
    path: null,
  };
}

function attachMotion(
  actor: PlayerActor,
  motion: PlayerActorMotion,
  path: RunnerPath | null,
  role: PlayerActorRole = 'RUNNER',
): PlayerActor {
  return {
    ...actor,
    role,
    base: motion.postMotionRole === 'ACTIVE' ? motion.endBase : null,
    motion,
    path,
  };
}

function buildMotion(
  startBase: BaseId,
  endBase: BaseId,
  reason: string,
  safe: boolean,
  { loop = false, postMotionRole }: { loop?: boolean; postMotionRole?: PlayerActorPostMotion } = {},
): { motion: PlayerActorMotion; path: RunnerPath } {
  const resolvedPost =
    postMotionRole ?? (!safe ? 'HOLD' : endBase === 'HOME' ? 'INACTIVE' : 'ACTIVE');
  const motion: PlayerActorMotion = {
    startBase,
    endBase,
    reason,
    safe,
    loop,
    postMotionRole: resolvedPost,
  };
  const path = buildRunnerPath({
    fromBase: startBase,
    toBase: endBase,
    loop,
  });
  return { motion, path };
}

function buildSteadyActors(
  input: PlayerActorInput,
  previousActors: PlayerActor[],
): PlayerActor[] {
  const actors = createEmptyPlayerActors();
  const gameState = input.gameState;
  if (!gameState) return actors;
  const usedSlots = new Set<number>();
  const previousByKey = new Map<string, PlayerActor>();
  for (const actor of previousActors) {
    if (actor.role !== 'INACTIVE') {
      previousByKey.set(actorKey(actor), actor);
    }
  }
  const claimSlot = (key: string): number => {
    const preferred = previousByKey.get(key)?.slot;
    if (preferred !== undefined && !usedSlots.has(preferred)) {
      usedSlots.add(preferred);
      return preferred;
    }
    for (const slot of OFFENSIVE_ACTOR_SLOTS) {
      if (!usedSlots.has(slot)) {
        usedSlots.add(slot);
        return slot;
      }
    }
    return MAX_OFFENSIVE_ACTORS - 1;
  };
  const place = (
    player: PlayerSummary | BatterInfo | null | undefined,
    role: PlayerActorRole,
    base: BaseId | null,
    batterSide: PlayerActorSide = null,
  ) => {
    if (!player) return;
    const key = actorKeyFromPlayer(player.id, player.name);
    const slot = claimSlot(key);
    const previous = previousByKey.get(key);
    actors[slot] = {
      ...makeActorFromPlayer(slot, player, role, base, batterSide ?? previous?.batterSide ?? null),
      speed: playerSpeed(player) ?? previous?.speed ?? null,
      motion: null,
      path: null,
    };
  };

  for (const [field, base] of BASE_FIELD_NAMES) {
    place(gameState.bases?.[field], 'RUNNER', base);
  }
  const batter = input.currentBatter ?? gameState.current_batter;
  if (batter) {
    place(batter, 'BATTER', null, baseSideFromBatter(batter));
  }
  return actors;
}

function buildSteadyWithPreviousBases(
  input: PlayerActorInput,
  previousActors: PlayerActor[],
): PlayerActor[] {
  if (input.previousBases && !input.gameState) {
    const syntheticState = {
      bases: input.previousBases,
      current_batter: input.previousBatter ?? input.currentBatter,
    } as unknown as GameState;
    return buildSteadyActors(
      { ...input, gameState: syntheticState, currentBatter: input.previousBatter ?? input.currentBatter },
      previousActors,
    );
  }
  return buildSteadyActors(input, previousActors);
}

function resolveExistingRunner(
  actor: PlayerActor,
  event: BaserunningEventTelemetry | undefined,
  newBases: Bases | null | undefined,
  baserunning: BaserunningTelemetry | null | undefined,
): PlayerActor {
  const startBase = normalizeBaseId(event?.start_base ?? actor.base ?? 'FIRST');
  const reason = String(event?.reason ?? '');
  const eventEnd = event?.end_base ? normalizeBaseId(event.end_base) : null;
  const safe = event?.safe !== false;
  const newBase = findBaseForPlayer(newBases, actor.playerId);

  if (event && reason.toLowerCase().includes('held')) {
    return {
      ...actor,
      role: 'RUNNER',
      base: newBase ?? actor.base,
      motion: null,
      path: null,
    };
  }

  if (event) {
    if (eventEnd !== null) {
      const { motion, path } = buildMotion(startBase, eventEnd, reason || 'baserunning', safe);
      return attachMotion(actor, motion, path);
    }
    if (reason.toLowerCase().includes('out') || safe === false) {
      const endBase = newBase ?? nextBase(startBase);
      const { motion, path } = buildMotion(startBase, endBase, reason || 'out', false, {
        postMotionRole: 'HOLD',
      });
      return attachMotion(actor, motion, path);
    }
  }

  if (newBase !== null) {
    if (actor.base && actor.base !== newBase) {
      const { motion, path } = buildMotion(actor.base, newBase, 'base_advance', true);
      return attachMotion(actor, motion, path);
    }
    return {
      ...actor,
      role: 'RUNNER',
      base: newBase,
      motion: null,
      path: null,
    };
  }

  if (compactHasId(baserunning?.run_scorers, actor)) {
    const from = actor.base ?? (event ? startBase : 'THIRD');
    const { motion, path } = buildMotion(from, 'HOME', 'run_scored', true, {
      postMotionRole: 'INACTIVE',
    });
    return attachMotion(actor, motion, path);
  }
  if (compactHasId(baserunning?.out_runners, actor)) {
    const from = actor.base ?? (event ? startBase : 'FIRST');
    const { motion, path } = buildMotion(from, nextBase(from), 'out_on_base', false, {
      postMotionRole: 'HOLD',
    });
    return attachMotion(actor, motion, path);
  }

  return {
    ...actor,
    role: 'INACTIVE',
    base: null,
    motion: null,
    path: null,
  };
}

function resolveBatterActor(
  batterActor: PlayerActor,
  event: BaserunningEventTelemetry | undefined,
  newBases: Bases | null | undefined,
  baserunning: BaserunningTelemetry | null | undefined,
  pitchResult: string | null | undefined,
): PlayerActor {
  const reason = String(event?.reason ?? '');
  const normalizedResult = String(pitchResult ?? '').trim().toUpperCase();
  const isNonRunnerResult = NON_RUNNER_PITCH_RESULTS.has(normalizedResult);
  const isFairInPlay = FAIR_BATTED_BALL_IN_PLAY_RESULTS.has(normalizedResult);
  const newBase = findBaseForPlayer(newBases, batterActor.playerId);
  const startBase = normalizeBaseId(event?.start_base ?? 'HOME');

  if (isNonRunnerResult && newBase === null && !compactHasId(baserunning?.run_scorers, batterActor)) {
    return {
      ...batterActor,
      role: 'BATTER',
      base: null,
      motion: null,
      path: null,
    };
  }

  if (event) {
    const rawEnd = event.end_base ? normalizeBaseId(event.end_base) : null;
    if (rawEnd !== null) {
      const isLoop = rawEnd === 'HOME' && (startBase === 'HOME' || reason.toLowerCase().includes('home_run'));
      const safe = event.safe !== false && !reason.toLowerCase().includes('out');
      const { motion, path } = buildMotion(startBase, rawEnd, reason || 'batter_runner', safe, {
        loop: isLoop,
        postMotionRole: safe ? (rawEnd === 'HOME' ? 'INACTIVE' : 'ACTIVE') : 'HOLD',
      });
      return attachMotion(batterActor, motion, path);
    }
    if (reason.toLowerCase().includes('batter_out') && !isNonRunnerResult) {
      const { motion, path } = buildMotion('HOME', 'FIRST', 'batter_out', false, {
        postMotionRole: 'HOLD',
      });
      return attachMotion(batterActor, motion, path);
    }
  }

  if (newBase !== null) {
    const { motion, path } = buildMotion('HOME', newBase, reason || 'batter_runner', true);
    return attachMotion(batterActor, motion, path);
  }
  if (compactHasId(baserunning?.run_scorers, batterActor)) {
    const { motion, path } = buildMotion('HOME', 'HOME', 'home_run', true, {
      loop: true,
      postMotionRole: 'INACTIVE',
    });
    return attachMotion(batterActor, motion, path);
  }
  if (compactHasId(baserunning?.out_runners, batterActor)) {
    const { motion, path } = buildMotion('HOME', 'FIRST', 'batter_out', false, {
      postMotionRole: 'HOLD',
    });
    return attachMotion(batterActor, motion, path);
  }
  if (
    event &&
    (reason.toLowerCase().includes('out') || event.safe === false) &&
    !isNonRunnerResult
  ) {
    const endBase = event.end_base ? normalizeBaseId(event.end_base) : 'FIRST';
    const { motion, path } = buildMotion('HOME', endBase, reason || 'batter_out', false, {
      postMotionRole: 'HOLD',
    });
    return attachMotion(batterActor, motion, path);
  }
  if (isFairInPlay) {
    if (normalizedResult === 'HOME_RUN') {
      const { motion, path } = buildMotion('HOME', 'HOME', 'home_run', true, {
        loop: true,
        postMotionRole: 'INACTIVE',
      });
      return attachMotion(batterActor, motion, path);
    }
    const { motion, path } = buildMotion('HOME', 'FIRST', 'in_play_out', false, {
      postMotionRole: 'HOLD',
    });
    return attachMotion(batterActor, motion, path);
  }
  return {
    ...batterActor,
    role: 'BATTER',
    base: null,
    motion: null,
    path: null,
  };
}

function buildTransitionActors(
  input: PlayerActorInput,
  previousActors: PlayerActor[],
): PlayerActor[] {
  const actors = createEmptyPlayerActors();
  const gameState = input.gameState;
  const newBases = gameState?.bases ?? null;
  const events = input.baserunning?.events ?? [];
  const previousByKey = new Map<string, PlayerActor>();
  for (const actor of previousActors) {
    if (actor.role !== 'INACTIVE') previousByKey.set(actorKey(actor), actor);
  }

  const usedSlots = new Set<number>();
  for (const actor of previousActors) {
    if (actor.role !== 'INACTIVE') usedSlots.add(actor.slot);
  }
  const allocateSlot = (key: string): number => {
    const preferred = previousByKey.get(key)?.slot;
    if (preferred !== undefined) return preferred;
    for (const slot of OFFENSIVE_ACTOR_SLOTS) {
      if (!usedSlots.has(slot)) {
        usedSlots.add(slot);
        return slot;
      }
    }
    return MAX_OFFENSIVE_ACTORS - 1;
  };

  let batterActor: PlayerActor | null = null;
  for (const actor of previousActors) {
    if (actor.role === 'BATTER') {
      batterActor = actor;
      break;
    }
  }
  if (!batterActor && input.previousBatter) {
    const key = actorKeyFromPlayer(input.previousBatter.id, input.previousBatter.name);
    batterActor = makeActorFromPlayer(
      allocateSlot(key),
      input.previousBatter,
      'BATTER',
      null,
      baseSideFromBatter(input.previousBatter),
    );
  }

  const eventForBatter = batterActor
    ? events.find((event) => eventMatchesActor(event, batterActor as PlayerActor))
    : undefined;
  if (batterActor) {
    const resolved = resolveBatterActor(
      batterActor,
      eventForBatter,
      newBases,
      input.baserunning,
      input.pitchResult,
    );
    actors[resolved.slot] = resolved;
  }

  for (const actor of previousActors) {
    if (actor.role !== 'RUNNER') continue;
    const event = events.find((item) => eventMatchesActor(item, actor));
    const resolved = resolveExistingRunner(actor, event, newBases, input.baserunning);
    actors[resolved.slot] = resolved;
  }

  // If new state contains runners not represented by the previous actors (e.g.
  // a caller starts observing mid-play), include them as steady runners if room.
  if (newBases) {
    for (const [field, base] of BASE_FIELD_NAMES) {
      const runner = newBases[field];
      if (!runner) continue;
      const key = actorKeyFromPlayer(runner.id, runner.name);
      if (actors.some((actor) => actor.role !== 'INACTIVE' && actorKey(actor) === key)) {
        continue;
      }
      const slot = allocateSlot(key);
      if (actors[slot].role === 'INACTIVE') {
        actors[slot] = makeActorFromPlayer(slot, runner, 'RUNNER', base);
      }
    }
  }

  return actors;
}

export function derivePlayerActors(
  input: PlayerActorInput,
  previousActors: PlayerActor[] = createEmptyPlayerActors(),
): PlayerActor[] {
  const phase = String(input.phase ?? '').toUpperCase();
  if (phase === 'AWAITING_RUNNER_DECISIONS') {
    return previousActors.length === MAX_OFFENSIVE_ACTORS
      ? previousActors.map((actor) => ({ ...actor }))
      : createEmptyPlayerActors();
  }

  const hasTransition =
    Boolean(input.baserunning) ||
    Boolean(input.baserunning?.events?.length) ||
    ACTIVE_PLAY_PHASES.has(phase);
  const hasPreviousActors = previousActors.some((actor) => actor.role !== 'INACTIVE');
  if (hasTransition && hasPreviousActors) {
    return buildTransitionActors(input, previousActors);
  }
  if (hasTransition && !hasPreviousActors) {
    if (input.previousBatter) {
      return buildTransitionActors(input, previousActors);
    }
    return buildSteadyActors(input, previousActors);
  }
  if (!input.gameState && input.previousBases) {
    return buildSteadyWithPreviousBases(input, previousActors);
  }
  return buildSteadyActors(input, previousActors);
}

export function reducePlayerActors(
  previousActors: PlayerActor[],
  input: PlayerActorInput,
): PlayerActor[] {
  return derivePlayerActors(input, previousActors);
}

export function activePlayerActors(actors: PlayerActor[]): PlayerActor[] {
  return actors.filter((actor) => actor.role !== 'INACTIVE');
}

const LEG_DISTANCE_FT = 90;
const DEFAULT_SPEED_RATING = 65;

/**
 * Converts a Player speed rating into an animation duration using the same
 * timing curves as backend runner_timing.py (no separate speed model).
 */
export function motionDuration(actor: PlayerActor): number {
  const rawSpeed = actor.speed;
  const speed =
    rawSpeed !== null && rawSpeed !== undefined && Number.isFinite(rawSpeed)
      ? Math.max(0, Math.min(100, rawSpeed))
      : DEFAULT_SPEED_RATING;
  const t90 = 3.35 + ((100 - speed) / 100) * 0.85;
  const total = actor.path?.totalLength ?? LEG_DISTANCE_FT;
  const baseSeconds = (total / LEG_DISTANCE_FT) * t90;
  if ((actor.motion?.startBase ?? null) === 'HOME' && total > 0) {
    const homeToFirst = 4.85 - (speed / 100) * 0.85;
    return Math.max(0.45, baseSeconds + (homeToFirst - t90));
  }
  return Math.max(0.45, baseSeconds * 0.85);
}

export function actorAtBase(actors: PlayerActor[], base: BaseId): PlayerActor | null {
  return actors.find((actor) => actor.role !== 'INACTIVE' && actor.base === base) ?? null;
}
