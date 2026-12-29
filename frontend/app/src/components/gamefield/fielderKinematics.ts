import {
  FIELDERS,
  FIELDING_ZONES,
  isPointInFieldingZone,
  type FieldingZoneDef,
} from '../../services/fielders';
import type {
  ActiveDefenseFielder,
  BattedBallSample,
  FieldingRolesTelemetry,
  ThrowTelemetry,
  TrajectoryEvent,
} from '../../types/api';
import { sampleBattedBallTrajectory } from './battedBallTrajectory';
import {
  resolveThrowEndTime,
  resolveThrowStartTime,
  resolveThrowTargetPoint,
} from './playTimeline';

export type PursuitPhase = 'REACTING' | 'PURSUING' | 'CAMPED_WAITING' | 'CATCHING';

export interface BackendPursuitTelemetry {
  chaseSpeedFps?: number | null;
  reactionDelaySec?: number | null;
  catchType?: string | null;
  directionAngleDeg?: number | null;
}

export interface FielderPursuitParams {
  startStatcast: [number, number] | [number, number, number];
  targetStatcast: [number, number] | [number, number, number];
  elapsedTime: number;
  totalDuration: number;
  reactionDelay?: number;
  baseSprintFps?: number;
  routeEfficiency?: number;
  isGroundBall?: boolean;
  telemetry?: BackendPursuitTelemetry;
}

export interface FielderPursuitState {
  currentScenePos: [number, number, number];
  gloveScenePos: [number, number, number];
  headingAngle: number;
  progress: number;
  hasBroken: boolean;
  isArrived: boolean;
  speedFps: number;
  phase: PursuitPhase;
  visualArriveTime: number;
  campedWaitSec: number;
  effortFactor: number;
  directionAngleDeg: number;
}

export interface CatchVisualProfile {
  ringColor: string;
  badgeLabel: string | null;
  isCaught: boolean;
  showRing: boolean;
  gloveElevationOffset: number;
}

export interface AllFieldersParams {
  activeFielderId?: string | null;
  activeStartStatcast?: [number, number] | [number, number, number] | null;
  activeTargetStatcast?: [number, number] | [number, number, number] | null;
  samples?: BattedBallSample[] | null;
  events?: TrajectoryEvent[] | null;
  elapsedTime: number;
  totalDuration: number;
  reactionDelay?: number;
  isFielded?: boolean;
  isGrounder?: boolean;
  chaseSpeedFps?: number | null;
  fieldingType?: string | null;
  reactionDelaySec?: number | null;
  directionAngleDeg?: number | null;
  /** Per-position sprint speeds (ft/s) hydrated from each fielder's Player. */
  fielderSprintSpeedsFps?: Record<string, number> | null;
  /** Per-position defensive profiles hydrated from activeDefense. */
  fielderProfiles?: Record<string, ActiveDefenseFielder> | null;
  /** Chronological throws during the play for cutoff alignment and relay pivots. */
  throws?: readonly ThrowTelemetry[] | null;
  /** Authoritative backend fielding role assignments (pursuer, cutoff, base covers). */
  fieldingRoles?: FieldingRolesTelemetry | null;
}

export interface FielderRenderState {
  id: string;
  scenePos: [number, number, number];
  glovePos?: [number, number, number];
  headingAngle: number;
  isPursuing: boolean;
  isArrived: boolean;
  phase?: PursuitPhase;
}

export interface KinematicSegment {
  startPos: [number, number, number]; // [x, y, z] in Three.js feet
  targetPos: [number, number, number];
  startTime: number;                  // Simulation timestamp when leg begins (s)
  reactionDelay: number;              // 0.18 - 0.45s (+0.08s for off-ball cover/backup)
  maxSprintFps: number;               // 23.0 - 30.5 ft/s from player speed rating
  effortFactor: number;               // 1.00 primary, 0.88 bag cover, 0.50 backup/shade
  tauAccel?: number;                  // Default 0.60s biomechanical sprint ramp
  brakeDecelFps2?: number;            // Default 20.0 ft/s^2 arrival deceleration
}

export function evaluateFielderSegment(
  seg: KinematicSegment,
  currentTime: number,
): { position: [number, number, number]; speedFps: number; arrived: boolean } {
  const dx = seg.targetPos[0] - seg.startPos[0];
  const dz = seg.targetPos[2] - seg.startPos[2];
  const totalDist = Math.hypot(dx, dz);

  if (totalDist < 1e-4) {
    return { position: [...seg.targetPos], speedFps: 0, arrived: true };
  }

  const tMove = currentTime - seg.startTime - seg.reactionDelay;
  if (tMove <= 0) {
    return { position: [...seg.startPos], speedFps: 0, arrived: false };
  }

  const vCap = seg.maxSprintFps * seg.effortFactor;
  if (!Number.isFinite(vCap) || vCap <= 0) {
    return { position: [...seg.startPos], speedFps: 0, arrived: false };
  }
  const tau = seg.tauAccel ?? 0.60;
  const aBrake = seg.brakeDecelFps2 ?? 20.0;

  // Closed-form distance under exponential acceleration: d(t') = vCap * [t' - tau * (1 - exp(-t'/tau))]
  const expTerm = Math.exp(-tMove / tau);
  const rawDist = vCap * (tMove - tau * (1 - expTerm));
  const rawSpeed = vCap * (1 - expTerm);

  // Smooth arrival braking within dBrake = vCap^2 / (2 * aBrake)
  const dBrake = (vCap * vCap) / (2 * aBrake);
  const cruiseLimit = Math.max(0, totalDist - dBrake);

  let traveled: number;
  let currentSpeed: number;

  if (rawDist <= cruiseLimit) {
    traveled = rawDist;
    currentSpeed = rawSpeed;
  } else {
    const overshoot = rawDist - cruiseLimit;
    const tBrakeTotal = (2 * dBrake) / Math.max(vCap, 1e-3);
    const tInBrake = Math.min(overshoot / Math.max(vCap, 1e-3), tBrakeTotal);
    const u = tInBrake / Math.max(tBrakeTotal, 1e-3);
    traveled = cruiseLimit + dBrake * (2 * u - u * u);
    currentSpeed = vCap * (1 - u);
  }

  const clampedDist = Math.min(traveled, totalDist);
  const ratio = clampedDist / totalDist;

  return {
    position: [
      seg.startPos[0] + dx * ratio,
      seg.targetPos[1],
      seg.startPos[2] + dz * ratio,
    ],
    speedFps: clampedDist >= totalDist ? 0 : currentSpeed,
    arrived: clampedDist >= totalDist - 0.05,
  };
}

const BASE_COORDS_STATCAST: Record<string, [number, number]> = {
  HOME: [0.0, 0.0],
  '1B': [63.64, 63.64],
  '2B': [0.0, 127.28],
  '3B': [-63.64, 63.64],
};

function isFiniteNumber(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value);
}

function isOutfielderId(id: string): boolean {
  return id === 'LF' || id === 'CF' || id === 'RF';
}

function headingToward(
  fromScene: [number, number, number],
  toScene: [number, number, number],
  fallback = 0.0,
): number {
  const dx = toScene[0] - fromScene[0];
  const dz = toScene[2] - fromScene[2];
  return Math.hypot(dx, dz) >= 0.1 ? Math.atan2(dx, dz) : fallback;
}

function getZoneMarginFt(fielderId: string, isGrounder?: boolean): number {
  if (isOutfielderId(fielderId)) {
    return 25.0;
  }
  if (isGrounder) {
    return fielderId === 'C' || fielderId === 'P' ? 0.0 : 8.0;
  }
  return 0.0;
}

interface ResolvedFielderProfile {
  startX: number;
  startY: number;
  pursuitBaseSprintFps: number;
  offBallMaxSprintFps: number;
  reactionDelaySec: number;
  hasExplicitReactionDelay: boolean;
  routeEfficiency: number;
  hasExplicitRouteEfficiency: boolean;
}

function resolveFielderProfile(
  fielderId: string,
  baseX: number,
  baseY: number,
  fielderProfiles: Record<string, ActiveDefenseFielder> | null | undefined,
  fielderSprintSpeedsFps: Record<string, number> | null | undefined,
  fallbackChaseSpeedFps: number | null | undefined,
  fallbackReactionDelay: number,
): ResolvedFielderProfile {
  const profile = fielderProfiles?.[fielderId];
  const startX = isFiniteNumber(profile?.x) ? profile.x : baseX;
  const startY = isFiniteNumber(profile?.y) ? profile.y : baseY;

  const hasProfileSprint = isFiniteNumber(profile?.sprint_speed_fps);
  const legacySprint = fielderSprintSpeedsFps?.[fielderId];
  const hasLegacySprint = isFiniteNumber(legacySprint);

  const hasExplicitRouteEfficiency = isFiniteNumber(profile?.route_efficiency);
  const routeEfficiency = hasExplicitRouteEfficiency
    ? Math.max(0.5, Math.min(1.0, profile.route_efficiency as number))
    : 0.93;

  const pursuitBaseSprintFps = hasProfileSprint
    ? (profile.sprint_speed_fps as number)
    : hasLegacySprint
      ? (legacySprint as number)
      : 27.0;

  const rawOffBallSprint = hasProfileSprint
    ? (profile.sprint_speed_fps as number)
    : hasLegacySprint
      ? (legacySprint as number)
      : isFiniteNumber(fallbackChaseSpeedFps)
        ? fallbackChaseSpeedFps
        : 27.0;

  const offBallMaxSprintFps = hasExplicitRouteEfficiency
    ? rawOffBallSprint * routeEfficiency
    : rawOffBallSprint;

  const hasExplicitReactionDelay = isFiniteNumber(profile?.reaction_delay_s);
  const reactionDelaySec = hasExplicitReactionDelay
    ? Math.max(0.0, profile.reaction_delay_s as number)
    : fallbackReactionDelay;

  return {
    startX,
    startY,
    pursuitBaseSprintFps,
    offBallMaxSprintFps,
    reactionDelaySec,
    hasExplicitReactionDelay,
    routeEfficiency,
    hasExplicitRouteEfficiency,
  };
}

interface ResolvedCutoffInfo {
  fielderId: string;
  target: [number, number];
  intendedBase: string | null;
  incomingThrow: ThrowTelemetry | null;
  outgoingThrow: ThrowTelemetry | null;
}

interface ResolvedCoverInfo {
  base: string;
  target: [number, number];
  explicit: boolean;
}

function resolveDefensiveRoles(
  activeId: string | null,
  activeTargetStatcast: [number, number] | [number, number, number] | null | undefined,
  isGrounder: boolean | undefined,
  sortedThrows: readonly ThrowTelemetry[],
  fieldingRoles: FieldingRolesTelemetry | null | undefined,
): { cutoff: ResolvedCutoffInfo | null; covers: Map<string, ResolvedCoverInfo> } {
  let cutoff: ResolvedCutoffInfo | null = null;
  const firstCutoffThrow =
    sortedThrows.find((t) => Boolean(t.is_cutoff) && Boolean(t.receiver_id)) ?? null;

  if (fieldingRoles?.cutoff?.fielder_id) {
    const fid = fieldingRoles.cutoff.fielder_id.toUpperCase();
    if (fid !== activeId) {
      const incomingThrow =
        sortedThrows.find(
          (t) => Boolean(t.is_cutoff) && String(t.receiver_id ?? '').toUpperCase() === fid,
        ) ??
        sortedThrows.find((t) => String(t.receiver_id ?? '').toUpperCase() === fid) ??
        null;
      const outgoingThrow =
        sortedThrows.find((t) => String(t.thrower_id ?? '').toUpperCase() === fid) ?? null;
      let target: [number, number] | null = null;
      if (incomingThrow && Array.isArray(incomingThrow.target_point)) {
        const pt = resolveThrowTargetPoint(incomingThrow);
        if (pt !== null) target = [pt[0], pt[1]];
      }
      if (
        target === null &&
        Array.isArray(fieldingRoles.cutoff.target) &&
        fieldingRoles.cutoff.target.length >= 2 &&
        isFiniteNumber(fieldingRoles.cutoff.target[0]) &&
        isFiniteNumber(fieldingRoles.cutoff.target[1])
      ) {
        target = [fieldingRoles.cutoff.target[0], fieldingRoles.cutoff.target[1]];
      }
      if (target !== null) {
        const rawBase =
          fieldingRoles.cutoff.intended_base ??
          outgoingThrow?.target_base ??
          incomingThrow?.target_base ??
          null;
        cutoff = {
          fielderId: fid,
          target,
          intendedBase: rawBase ? String(rawBase).toUpperCase() : null,
          incomingThrow,
          outgoingThrow,
        };
      }
    }
  } else if (firstCutoffThrow) {
    const fid = String(firstCutoffThrow.receiver_id).toUpperCase();
    if (fid !== activeId) {
      const pt = resolveThrowTargetPoint(firstCutoffThrow);
      if (pt !== null) {
        const outgoingThrow =
          sortedThrows.find((t) => String(t.thrower_id ?? '').toUpperCase() === fid) ?? null;
        cutoff = {
          fielderId: fid,
          target: [pt[0], pt[1]],
          intendedBase: firstCutoffThrow.target_base
            ? String(firstCutoffThrow.target_base).toUpperCase()
            : null,
          incomingThrow: firstCutoffThrow,
          outgoingThrow,
        };
      }
    }
  }

  const covers = new Map<string, ResolvedCoverInfo>();
  const coveredBases = new Set<string>();
  const requestedBases = new Set<string>();
  const explicitCovers = fieldingRoles?.covers;

  if (explicitCovers) {
    for (const [rawBase, assignment] of Object.entries(explicitCovers)) {
      const base = rawBase.toUpperCase();
      requestedBases.add(base);
      const fid = String(assignment?.fielder_id ?? '').toUpperCase();
      if (!fid || fid === activeId || fid === cutoff?.fielderId || covers.has(fid)) {
        continue;
      }
      let target: [number, number] | null = null;
      if (
        Array.isArray(assignment.target) &&
        assignment.target.length >= 2 &&
        isFiniteNumber(assignment.target[0]) &&
        isFiniteNumber(assignment.target[1])
      ) {
        target = [assignment.target[0], assignment.target[1]];
      } else if (BASE_COORDS_STATCAST[base]) {
        target = BASE_COORDS_STATCAST[base];
      }
      if (target !== null) {
        covers.set(fid, { base, target, explicit: true });
        coveredBases.add(base);
      }
    }
  }

  const shouldFillBase = (base: string) => !explicitCovers || requestedBases.has(base);

  if (activeTargetStatcast) {
    const targetX = activeTargetStatcast[0];
    const targetY = activeTargetStatcast[1];
    const isFirstSideGrounder = Boolean(isGrounder) && targetX > 15.0 && targetY < 110.0;

    const assignDefaultCover = (base: string, candidateIds: readonly string[]) => {
      if (coveredBases.has(base) || !shouldFillBase(base)) return;
      const baseTarget = BASE_COORDS_STATCAST[base];
      if (!baseTarget) return;
      for (const candidate of candidateIds) {
        if (candidate !== activeId && candidate !== cutoff?.fielderId && !covers.has(candidate)) {
          covers.set(candidate, { base, target: baseTarget, explicit: false });
          coveredBases.add(base);
          return;
        }
      }
    };

    if (!coveredBases.has('1B')) {
      const preferPitcherFirst =
        activeId === '1B' ||
        cutoff?.fielderId === '1B' ||
        (isFirstSideGrounder && activeId !== 'P' && cutoff?.fielderId !== 'P');
      assignDefaultCover('1B', preferPitcherFirst ? ['P', '1B'] : ['1B', 'P']);
    }

    if (!coveredBases.has('2B')) {
      let secondOrder: readonly string[];
      if (activeId === 'SS' || cutoff?.fielderId === 'SS') {
        secondOrder = ['2B', 'SS'];
      } else if (activeId === '2B' || cutoff?.fielderId === '2B') {
        secondOrder = ['SS', '2B'];
      } else {
        secondOrder = targetX > 0.0 ? ['SS', '2B'] : ['2B', 'SS'];
      }
      assignDefaultCover('2B', secondOrder);
    }

    if (!coveredBases.has('3B')) {
      assignDefaultCover('3B', ['3B', 'SS', 'P']);
    }

    if (!coveredBases.has('HOME')) {
      assignDefaultCover('HOME', ['C', 'P']);
    }
  }

  return { cutoff, covers };
}

function sampleTrajectoryAtTime(
  t: number,
  samples: BattedBallSample[] | null | undefined,
  targetX: number,
  targetY: number,
  totalDuration: number,
  events?: readonly TrajectoryEvent[] | null,
): [number, number] {
  const dur = Math.max(0.05, totalDuration);
  if (samples && samples.length >= 2) {
    const sampled = sampleBattedBallTrajectory(samples, t, dur, events);
    return [sampled.pos[0], sampled.pos[1]];
  }
  const u = Math.max(0.0, Math.min(1.0, t / dur));
  return [targetX * u, targetY * u];
}

function analyzeZoneTrajectory(
  samples: BattedBallSample[] | null | undefined,
  targetX: number,
  targetY: number,
  totalDuration: number,
  zone: FieldingZoneDef,
  marginFt: number,
  events?: readonly TrajectoryEvent[] | null,
): { enters: boolean; aimX: number; aimY: number; tExit: number } {
  const dur = Math.max(0.05, totalDuration);
  const steps = 64;
  let enters = false;
  let aimX = targetX;
  let aimY = targetY;
  let tExit = 0.0;

  for (let i = 1; i <= steps; i++) {
    const t = (i / steps) * dur;
    const [px, py] = sampleTrajectoryAtTime(t, samples, targetX, targetY, dur, events);
    if (isPointInFieldingZone(zone, px, py, marginFt)) {
      enters = true;
      aimX = px;
      aimY = py;
      tExit = t;
    }
  }
  return { enters, aimX, aimY, tExit };
}

function findTimeBallCrossesDepth(
  samples: BattedBallSample[] | null | undefined,
  targetX: number,
  targetY: number,
  totalDuration: number,
  yDepth: number,
  events?: readonly TrajectoryEvent[] | null,
): number {
  const dur = Math.max(0.05, totalDuration);
  const steps = 64;
  for (let i = 1; i <= steps; i++) {
    const t = (i / steps) * dur;
    const [, py] = sampleTrajectoryAtTime(t, samples, targetX, targetY, dur, events);
    if (py >= yDepth) {
      return t;
    }
  }
  return dur;
}

/**
 * Converts Statcast field coordinates (+x right field, +y toward CF, +z height)
 * into Three.js scene coordinates (+x right, +y height, -z toward home plate / away from CF).
 */
export function statcastToScene(
  x: number,
  y: number,
  z: number = 0.0,
): [number, number, number] {
  return [x, z, -y];
}

/**
 * Statcast directional cone modifier relative to Home Plate [0, 0, 0].
 * 0 deg = straight in toward plate, 90 deg = lateral, 180 deg = straight back toward wall.
 */
export function computeDirectionalPenalty(
  startPos: [number, number, number],
  targetPos: [number, number, number],
): { speedMult: number; turnDelaySec: number; angleDeg: number } {
  const toHomeX = -startPos[0];
  const toHomeZ = -startPos[2];
  const homeDist = Math.hypot(toHomeX, toHomeZ);

  const runX = targetPos[0] - startPos[0];
  const runZ = targetPos[2] - startPos[2];
  const runDist = Math.hypot(runX, runZ);

  if (homeDist < 1e-3 || runDist < 1e-3) {
    return { speedMult: 1.0, turnDelaySec: 0.0, angleDeg: 0 };
  }

  const cosAlpha = Math.max(
    -1,
    Math.min(1, (toHomeX * runX + toHomeZ * runZ) / (homeDist * runDist)),
  );
  const angleDeg = (Math.acos(cosAlpha) * 180) / Math.PI;

  if (angleDeg >= 150) {
    return { speedMult: 0.86, turnDelaySec: 0.08, angleDeg };
  }
  if (angleDeg > 60) {
    return { speedMult: 0.97, turnDelaySec: 0.03, angleDeg };
  }
  return { speedMult: 1.0, turnDelaySec: 0.0, angleDeg };
}

/**
 * Computes physical kinematic pursuit positioning, phase, and heading for a fielder
 * via evaluateFielderSegment, decoupling sprint speed from totalDuration.
 */
export function computeFielderPursuit(params: FielderPursuitParams): FielderPursuitState {
  const {
    startStatcast,
    targetStatcast,
    elapsedTime,
    totalDuration,
    reactionDelay = 0.28,
    baseSprintFps = 27.0,
    routeEfficiency = 0.93,
    isGroundBall = false,
    telemetry,
  } = params;

  const startX = startStatcast[0];
  const startY = startStatcast[1];
  const targetX = targetStatcast[0];
  const targetY = targetStatcast[1];
  const targetZ = targetStatcast.length > 2 ? (targetStatcast[2] as number) : 0.0;

  const startPos = statcastToScene(startX, startY, 0.0);
  const targetPos = statcastToScene(targetX, targetY, 0.0);
  const effDuration = Math.max(0.05, totalDuration);

  const deltaX = targetX - startX;
  const deltaZ = -(targetY - startY);
  const dist = Math.hypot(deltaX, deltaZ);
  const headingAngle = dist >= 0.1 ? Math.atan2(deltaX, deltaZ) : 0.0;

  const dir = computeDirectionalPenalty(startPos, targetPos);
  const effectiveMaxSpeed =
    telemetry?.chaseSpeedFps ?? baseSprintFps * routeEfficiency * dir.speedMult;
  const effReaction =
    telemetry?.reactionDelaySec ?? reactionDelay + dir.turnDelaySec;
  const angleDeg = telemetry?.directionAngleDeg ?? dir.angleDeg;

  const tauAccel = 0.60;
  const truthTravelTime =
    dist > 1e-3 ? dist / Math.max(effectiveMaxSpeed, 1e-3) + tauAccel * 0.65 : 0;
  const truthArriveTime = effReaction + truthTravelTime;
  const surplusMargin = effDuration - truthArriveTime;

  const catchType = telemetry?.catchType ?? null;
  const isFullStridePlay =
    catchType === 'RUNNING_CATCH' ||
    catchType === 'SLIDING_CATCH' ||
    catchType === 'WALL_LEAP' ||
    catchType === 'UNFIELDED' ||
    surplusMargin <= 0.25;

  let effortFactor = 1.0;
  let brakeDecelFps2 = 20.0;

  if (isFullStridePlay) {
    effortFactor = 1.0;
    brakeDecelFps2 =
      catchType === 'SLIDING_CATCH' || catchType === 'WALL_LEAP' ? 120.0 : 65.0;
  } else if (isGroundBall) {
    const urgency = Math.max(0, Math.min(1, 1.0 - (surplusMargin - 0.15) / 1.0));
    effortFactor = 0.90 + 0.10 * urgency;
    brakeDecelFps2 = 28.0;
  } else {
    const urgency = Math.max(0, Math.min(1, 1.0 - (surplusMargin - 0.25) / 1.75));
    effortFactor = 0.78 + 0.22 * urgency;
    brakeDecelFps2 = 20.0;
  }

  const seg = {
    startPos,
    targetPos,
    startTime: 0,
    reactionDelay: effReaction,
    maxSprintFps: effectiveMaxSpeed,
    effortFactor,
    tauAccel,
    brakeDecelFps2,
  };
  const segResult = evaluateFielderSegment(seg, elapsedTime);
  const endResult = evaluateFielderSegment(seg, effDuration);
  const endTraveled = Math.hypot(
    endResult.position[0] - startPos[0],
    endResult.position[2] - startPos[2],
  );

  const visualTravelTime = truthTravelTime / effortFactor;
  const visualArriveTime = Math.min(effDuration, effReaction + visualTravelTime);
  const campedWaitSec = Math.max(0, effDuration - visualArriveTime);

  const atEventCompletion = elapsedTime >= effDuration;
  let currentScenePos: [number, number, number];
  let progress: number;
  let isArrived: boolean;

  if (atEventCompletion || dist < 1e-4) {
    currentScenePos = targetPos;
    progress = 1.0;
    isArrived = true;
  } else if (!Number.isFinite(effectiveMaxSpeed) || effectiveMaxSpeed <= 0) {
    currentScenePos = startPos;
    progress = 0.0;
    isArrived = false;
  } else if (endTraveled <= 1e-4) {
    // Sub-reaction-time rocket: smoothly close over effDuration without snapping
    const u = Math.min(1.0, Math.max(0.0, elapsedTime / effDuration));
    progress = u * u * (3.0 - 2.0 * u);
    currentScenePos = [
      startPos[0] + (targetPos[0] - startPos[0]) * progress,
      0.0,
      startPos[2] + (targetPos[2] - startPos[2]) * progress,
    ];
    isArrived = false;
  } else if (endTraveled < dist - 0.05) {
    // Smoothly normalize biomechanical curve so tight plays close the final feet without a catch-frame jump
    const segTraveled = Math.hypot(
      segResult.position[0] - startPos[0],
      segResult.position[2] - startPos[2],
    );
    progress = Math.min(1.0, Math.max(0.0, segTraveled / endTraveled));
    currentScenePos = [
      startPos[0] + (targetPos[0] - startPos[0]) * progress,
      0.0,
      startPos[2] + (targetPos[2] - startPos[2]) * progress,
    ];
    isArrived = progress >= 1.0 - 1e-4;
  } else {
    currentScenePos = segResult.position;
    const traveledDist = Math.hypot(
      currentScenePos[0] - startPos[0],
      currentScenePos[2] - startPos[2],
    );
    progress = Math.min(1.0, Math.max(0.0, traveledDist / dist));
    isArrived = segResult.arrived;
  }

  const hasBroken = atEventCompletion || elapsedTime > effReaction || endTraveled <= 1e-4;

  let phase: PursuitPhase;
  if (elapsedTime >= effDuration - 0.08) {
    phase = 'CATCHING';
  } else if (elapsedTime < effReaction) {
    phase = 'REACTING';
  } else if (isArrived) {
    phase = 'CAMPED_WAITING';
  } else {
    phase = 'PURSUING';
  }

  const gloveScenePos: [number, number, number] = [
    currentScenePos[0],
    targetZ * progress,
    currentScenePos[2],
  ];

  return {
    currentScenePos,
    gloveScenePos,
    headingAngle,
    progress,
    hasBroken,
    isArrived,
    speedFps: atEventCompletion ? 0 : segResult.speedFps,
    phase,
    visualArriveTime,
    campedWaitSec,
    effortFactor,
    directionAngleDeg: angleDeg,
  };
}

/**
 * Resolves styling and visual metadata for catch indicators and banner badges.
 */
export function getCatchVisualProfile(
  fieldingType: string | null | undefined,
): CatchVisualProfile {
  if (!fieldingType) {
    return {
      ringColor: '#6B7280',
      badgeLabel: null,
      isCaught: false,
      showRing: false,
      gloveElevationOffset: 0.0,
    };
  }

  switch (fieldingType.toUpperCase()) {
    case 'WALL_LEAP':
      return {
        ringColor: '#EF4444',
        badgeLabel: 'WALL LEAP',
        isCaught: true,
        showRing: true,
        gloveElevationOffset: 6.5,
      };
    case 'SLIDING_CATCH':
      return {
        ringColor: '#F59E0B',
        badgeLabel: 'SLIDING CATCH',
        isCaught: true,
        showRing: true,
        gloveElevationOffset: 1.2,
      };
    case 'GROUND_SCOOP':
      return {
        ringColor: '#3B82F6',
        badgeLabel: 'FIELDED',
        isCaught: true,
        showRing: true,
        gloveElevationOffset: 0.5,
      };
    case 'BACKHAND_PICK':
      return {
        ringColor: '#3B82F6',
        badgeLabel: 'BACKHAND PICK',
        isCaught: true,
        showRing: true,
        gloveElevationOffset: 0.5,
      };
    case 'ROUTINE_FLY_CATCH':
      return {
        ringColor: '#10B981',
        badgeLabel: 'ROUTINE CATCH',
        isCaught: true,
        showRing: true,
        gloveElevationOffset: 3.5,
      };
    case 'RUNNING_CATCH':
      return {
        ringColor: '#10B981',
        badgeLabel: 'RUNNING CATCH',
        isCaught: true,
        showRing: true,
        gloveElevationOffset: 3.5,
      };
    case 'UNFIELDED':
    case 'HOME_RUN':
    case 'FOUL':
    default:
      return {
        ringColor: '#6B7280',
        badgeLabel: null,
        isCaught: false,
        showRing: false,
        gloveElevationOffset: 0.0,
      };
  }
}

/**
 * Computes positions for all 9 defensive fielders across [0, playEndTime]:
 * - Primary pursuer runs toward targetStatcast and pivots cleanly toward throw target on release.
 * - Cut-off infielder, base covers, pitcher backup, and non-primary outfielders rotate
 *   immediately on all batted balls using each fielder's individual profile ratings.
 */
export function computeAllFielderPositions(
  params: AllFieldersParams,
): Map<string, FielderRenderState> {
  const {
    activeFielderId,
    activeStartStatcast,
    activeTargetStatcast,
    samples,
    events,
    elapsedTime,
    totalDuration,
    reactionDelay = 0.25,
    isFielded,
    isGrounder,
    chaseSpeedFps,
    fieldingType,
    reactionDelaySec,
    directionAngleDeg,
    fielderSprintSpeedsFps,
    fielderProfiles,
    throws,
    fieldingRoles,
  } = params;

  const result = new Map<string, FielderRenderState>();
  const activeId = activeFielderId ? activeFielderId.toUpperCase() : null;
  const effDuration = Math.max(0.05, totalDuration);
  const sortedThrows =
    Array.isArray(throws) && throws.length > 0
      ? [...throws].sort((a, b) => resolveThrowStartTime(a) - resolveThrowStartTime(b))
      : [];
  const { cutoff, covers } = resolveDefensiveRoles(
    activeId,
    activeTargetStatcast,
    isGrounder,
    sortedThrows,
    fieldingRoles,
  );
  const activeIsOutfielder = activeId !== null && isOutfielderId(activeId);

  for (const fielder of FIELDERS) {
    const profile = resolveFielderProfile(
      fielder.id,
      fielder.x,
      fielder.y,
      fielderProfiles,
      fielderSprintSpeedsFps,
      chaseSpeedFps,
      reactionDelay,
    );
    const startPos = statcastToScene(profile.startX, profile.startY, 0.0);

    if (activeId !== null && fielder.id === activeId && activeTargetStatcast) {
      const start: [number, number] = activeStartStatcast
        ? [activeStartStatcast[0], activeStartStatcast[1]]
        : [profile.startX, profile.startY];
      const pursuerThrow =
        sortedThrows.find((t) => String(t.thrower_id ?? '').toUpperCase() === fielder.id) ?? null;
      const pursuerThrowTarget = pursuerThrow ? resolveThrowTargetPoint(pursuerThrow) : null;
      const pursuerThrowStart = pursuerThrow ? resolveThrowStartTime(pursuerThrow) : Infinity;

      if (isFielded === false) {
        const startScene = statcastToScene(start[0], start[1], 0.0);
        const targetScene = statcastToScene(activeTargetStatcast[0], activeTargetStatcast[1], 0.0);

        const rawSpeed = isFiniteNumber(chaseSpeedFps)
          ? chaseSpeedFps
          : isFiniteNumber(fielderProfiles?.[fielder.id]?.sprint_speed_fps)
            ? profile.pursuitBaseSprintFps *
              (profile.hasExplicitRouteEfficiency ? profile.routeEfficiency : 1.0)
            : profile.pursuitBaseSprintFps;
        const speed = Math.max(0.0, rawSpeed);
        const effReaction = isFiniteNumber(reactionDelaySec)
          ? reactionDelaySec
          : profile.hasExplicitReactionDelay
            ? profile.reactionDelaySec
            : Math.min(reactionDelay, effDuration * 0.5);

        const segRes = evaluateFielderSegment(
          {
            startPos: startScene,
            targetPos: targetScene,
            startTime: 0.0,
            reactionDelay: effReaction,
            maxSprintFps: speed,
            effortFactor: 1.0,
            tauAccel: 0.60,
            brakeDecelFps2: 65.0,
          },
          elapsedTime,
        );

        let headingAngle = headingToward(startScene, targetScene, 0.0);
        if (
          pursuerThrowTarget !== null &&
          elapsedTime >= pursuerThrowStart &&
          segRes.arrived
        ) {
          headingAngle = headingToward(
            segRes.position,
            statcastToScene(pursuerThrowTarget[0], pursuerThrowTarget[1], 0.0),
            headingAngle,
          );
        }

        result.set(fielder.id, {
          id: fielder.id,
          scenePos: segRes.position,
          glovePos: segRes.position,
          headingAngle,
          isPursuing: true,
          isArrived: false,
        });
      } else {
        const pursuit = computeFielderPursuit({
          startStatcast: start,
          targetStatcast: activeTargetStatcast,
          elapsedTime,
          totalDuration: effDuration,
          reactionDelay: profile.reactionDelaySec,
          baseSprintFps: profile.pursuitBaseSprintFps,
          routeEfficiency: profile.routeEfficiency,
          isGroundBall: Boolean(isGrounder),
          telemetry: {
            chaseSpeedFps,
            catchType: fieldingType,
            reactionDelaySec,
            directionAngleDeg,
          },
        });

        let headingAngle = pursuit.headingAngle;
        let phase: PursuitPhase | undefined = pursuit.phase;
        if (pursuerThrowTarget !== null && elapsedTime >= effDuration) {
          headingAngle = headingToward(
            pursuit.currentScenePos,
            statcastToScene(pursuerThrowTarget[0], pursuerThrowTarget[1], 0.0),
            headingAngle,
          );
          phase = undefined;
        }

        result.set(fielder.id, {
          id: fielder.id,
          scenePos: pursuit.currentScenePos,
          glovePos: pursuit.gloveScenePos,
          headingAngle,
          isPursuing: true,
          isArrived: pursuit.isArrived,
          phase,
        });
      }
      continue;
    }

    // Off-ball fielder roles: cutoff, base coverage, pitcher backup, zone chase, or shade
    if (activeTargetStatcast) {
      const targetX = activeTargetStatcast[0];
      const targetY = activeTargetStatcast[1];
      const isOutfielder = isOutfielderId(fielder.id);
      const maxSprint = profile.offBallMaxSprintFps;
      const baseReact = profile.hasExplicitReactionDelay
        ? profile.reactionDelaySec
        : Math.min(reactionDelay, effDuration * 0.4);
      const cutoffReact = baseReact + 0.06;
      const secondaryReact = baseReact + 0.08;

      if (cutoff && fielder.id === cutoff.fielderId) {
        const cutoffScene = statcastToScene(cutoff.target[0], cutoff.target[1], 0.0);
        const segRes = evaluateFielderSegment(
          {
            startPos,
            targetPos: cutoffScene,
            startTime: 0.0,
            reactionDelay: cutoffReact,
            maxSprintFps: maxSprint,
            effortFactor: 0.94,
            tauAccel: 0.60,
          },
          elapsedTime,
        );

        const incomingArrival = cutoff.incomingThrow
          ? resolveThrowEndTime(cutoff.incomingThrow)
          : Infinity;
        const outgoingStart = cutoff.outgoingThrow
          ? resolveThrowStartTime(cutoff.outgoingThrow)
          : Infinity;
        const outgoingTarget = cutoff.outgoingThrow
          ? resolveThrowTargetPoint(cutoff.outgoingThrow)
          : null;

        let headingAngle = headingToward(startPos, cutoffScene, 0.0);
        if (
          outgoingTarget !== null &&
          (elapsedTime >= outgoingStart || elapsedTime >= incomingArrival)
        ) {
          headingAngle = headingToward(
            segRes.position,
            statcastToScene(outgoingTarget[0], outgoingTarget[1], 0.0),
            headingAngle,
          );
        } else if (segRes.arrived) {
          const incomingSample =
            cutoff.incomingThrow?.samples && cutoff.incomingThrow.samples.length > 0
              ? cutoff.incomingThrow.samples[0]
              : null;
          const throwerScene =
            incomingSample && isFiniteNumber(incomingSample[0]) && isFiniteNumber(incomingSample[1])
              ? statcastToScene(incomingSample[0], incomingSample[1], 0.0)
              : statcastToScene(targetX, targetY, 0.0);
          headingAngle = headingToward(segRes.position, throwerScene, headingAngle);
        }

        result.set(fielder.id, {
          id: fielder.id,
          scenePos: segRes.position,
          headingAngle,
          isPursuing: false,
          isArrived: segRes.arrived,
        });
        continue;
      }

      const cover = covers.get(fielder.id);
      if (
        Boolean(isGrounder) &&
        fielder.id === '3B' &&
        activeId === 'SS' &&
        !cover?.explicit
      ) {
        const shadePos: [number, number, number] = [-52.0, 0.0, -86.0];
        const bagPos: [number, number, number] = cover
          ? statcastToScene(cover.target[0], cover.target[1], 0.0)
          : [-63.64, 0.0, -63.64];
        const tCutoff = findTimeBallCrossesDepth(samples, targetX, targetY, effDuration, 84.0, events);
        const leg1: KinematicSegment = {
          startPos,
          targetPos: shadePos,
          startTime: 0.0,
          reactionDelay: secondaryReact,
          maxSprintFps: maxSprint,
          effortFactor: 0.50,
          tauAccel: 0.60,
        };
        if (elapsedTime <= tCutoff) {
          const segRes = evaluateFielderSegment(leg1, elapsedTime);
          result.set(fielder.id, {
            id: fielder.id,
            scenePos: segRes.position,
            headingAngle: headingToward(startPos, shadePos, 0.0),
            isPursuing: false,
            isArrived: segRes.arrived,
          });
        } else {
          const pivot = evaluateFielderSegment(leg1, tCutoff);
          const segRes = evaluateFielderSegment(
            {
              startPos: pivot.position,
              targetPos: bagPos,
              startTime: tCutoff,
              reactionDelay: 0.0,
              maxSprintFps: maxSprint,
              effortFactor: 0.50,
              tauAccel: 0.60,
            },
            elapsedTime,
          );
          result.set(fielder.id, {
            id: fielder.id,
            scenePos: segRes.position,
            headingAngle: headingToward(pivot.position, bagPos, 0.0),
            isPursuing: false,
            isArrived: segRes.arrived,
          });
        }
        continue;
      }

      if (cover) {
        const bagPos = statcastToScene(cover.target[0], cover.target[1], 0.0);
        const segRes = evaluateFielderSegment(
          {
            startPos,
            targetPos: bagPos,
            startTime: 0.0,
            reactionDelay: secondaryReact,
            maxSprintFps: maxSprint,
            effortFactor: 0.88,
            tauAccel: 0.60,
          },
          elapsedTime,
        );
        const headingAngle = segRes.arrived
          ? headingToward(
              segRes.position,
              statcastToScene(targetX, targetY, 0.0),
              headingToward(startPos, bagPos, 0.0),
            )
          : headingToward(startPos, bagPos, 0.0);
        result.set(fielder.id, {
          id: fielder.id,
          scenePos: segRes.position,
          headingAngle,
          isPursuing: false,
          isArrived: segRes.arrived,
        });
        continue;
      }

      if (fielder.id === 'P' && (activeIsOutfielder || targetY > 175.0)) {
        const baseThrow =
          sortedThrows.find((t) => {
            const b = String(t.target_base ?? '').toUpperCase();
            return b === 'HOME' || b === '3B';
          }) ?? null;
        const backupBase =
          cutoff?.intendedBase === 'HOME' ||
          String(baseThrow?.target_base ?? '').toUpperCase() === 'HOME'
            ? 'HOME'
            : cutoff?.intendedBase === '3B' ||
                String(baseThrow?.target_base ?? '').toUpperCase() === '3B'
              ? '3B'
              : targetX < 0.0
                ? 'HOME'
                : '3B';
        const baseCoord = BASE_COORDS_STATCAST[backupBase];
        const rayX = baseCoord[0] - targetX;
        const rayY = baseCoord[1] - targetY;
        const rayLen = Math.hypot(rayX, rayY);
        const backupX = rayLen >= 1.0 ? baseCoord[0] + (rayX / rayLen) * 24.0 : baseCoord[0];
        const backupY = rayLen >= 1.0 ? baseCoord[1] + (rayY / rayLen) * 24.0 : baseCoord[1] - 24.0;
        const backupPos = statcastToScene(backupX, backupY, 0.0);
        const segRes = evaluateFielderSegment(
          {
            startPos,
            targetPos: backupPos,
            startTime: 0.0,
            reactionDelay: secondaryReact,
            maxSprintFps: maxSprint,
            effortFactor: 0.72,
            tauAccel: 0.60,
          },
          elapsedTime,
        );
        const headingAngle = segRes.arrived
          ? headingToward(
              segRes.position,
              statcastToScene(targetX, targetY, 0.0),
              headingToward(startPos, backupPos, 0.0),
            )
          : headingToward(startPos, backupPos, 0.0);
        result.set(fielder.id, {
          id: fielder.id,
          scenePos: segRes.position,
          headingAngle,
          isPursuing: false,
          isArrived: segRes.arrived,
        });
        continue;
      }

      let destX = targetX;
      let destY = targetY;
      let maxTravel = 0;
      let moveSpeed = 3.5;
      let maxMoveDuration: number | null = null;
      const targetR = Math.hypot(targetX, targetY);

      let usedInfieldChase = false;
      {
        const fielderZone = FIELDING_ZONES.find((z) => z.id === fielder.id);
        const marginFt = getZoneMarginFt(fielder.id, isGrounder);
        const zoneHit =
          fielderZone && targetR >= 1.0
            ? analyzeZoneTrajectory(samples, targetX, targetY, effDuration, fielderZone, marginFt, events)
            : { enters: false, aimX: targetX, aimY: targetY, tExit: 0.0 };

        const skipInfieldFlyChase =
          !isGrounder && isFielded === true && activeId !== null && !activeIsOutfielder;
        const pitcherCoversFirst = covers.get('P')?.base === '1B';
        const skipFirstBaseGrounderChase =
          Boolean(isGrounder) &&
          fielder.id === '1B' &&
          pitcherCoversFirst &&
          activeId !== null &&
          activeId !== '1B' &&
          !activeIsOutfielder;

        if (
          zoneHit.enters &&
          !isOutfielder &&
          fielder.id !== 'P' &&
          !skipInfieldFlyChase &&
          !skipFirstBaseGrounderChase &&
          (Boolean(isGrounder) || targetR <= 240.0)
        ) {
          destX = zoneHit.aimX;
          destY = zoneHit.aimY;
          moveSpeed = 0.85 * maxSprint;
          const stopT = isFielded ? Math.min(zoneHit.tExit, effDuration) : zoneHit.tExit;
          maxMoveDuration = Math.max(0.0, stopT - baseReact);
          maxTravel = moveSpeed * maxMoveDuration;
          usedInfieldChase = true;
        } else if (zoneHit.enters && isOutfielder) {
          destX = zoneHit.aimX;
          destY = zoneHit.aimY;
          moveSpeed = isFielded === false ? 0.80 * maxSprint : Math.min(8.0, 0.65 * maxSprint);
          const stopT = isFielded ? Math.min(zoneHit.tExit, effDuration) : zoneHit.tExit;
          maxMoveDuration = Math.max(0.0, stopT - baseReact);
          maxTravel = isFielded === false ? moveSpeed * maxMoveDuration : 14.0;
          usedInfieldChase = true;
        }
      }

      if (!usedInfieldChase) {
        if (isOutfielder && targetY > 175) {
          if (targetR >= 1.0) {
            destX = targetX + (targetX / targetR) * 25.0;
            destY = targetY + (targetY / targetR) * 25.0;
          }
          if (isFielded === false) {
            // Unfielded/gap ball: neighboring outfielders sprint smoothly to back up
            maxTravel = 40.0;
            moveSpeed = 0.65 * maxSprint;
          } else {
            // Caught fly ball: neighboring outfielders jog/shade naturally toward backup
            maxTravel = 14.0;
            moveSpeed = Math.min(8.0, 0.65 * maxSprint);
          }
        } else {
          // Subtle, realistic anticipation steps (max 1.0 - 3.5 ft) at walking pace
          maxTravel = isOutfielder ? 3.5 : (fielder.id === 'P' ? 1.0 : 2.0);
          moveSpeed = maxSprint <= 0.0 ? 0.0 : 3.5;
        }
      }

      const dx = destX - profile.startX;
      const dy = destY - profile.startY;
      const dist = Math.hypot(dx, dy);

      if (dist >= 1.0) {
        const unitX = dx / dist;
        const unitY = dy / dist;
        const targetTravel = Math.min(dist, maxTravel);
        const legTargetPos = statcastToScene(
          profile.startX + targetTravel * unitX,
          profile.startY + targetTravel * unitY,
          0.0,
        );
        const evalTime =
          maxMoveDuration !== null ? Math.min(elapsedTime, baseReact + maxMoveDuration) : elapsedTime;
        const segRes = evaluateFielderSegment(
          {
            startPos,
            targetPos: legTargetPos,
            startTime: 0.0,
            reactionDelay: baseReact,
            maxSprintFps: Math.max(0.0, moveSpeed),
            effortFactor: 1.0,
            tauAccel: 0.60,
          },
          evalTime,
        );
        const heading = Math.atan2(unitX, -unitY);

        result.set(fielder.id, {
          id: fielder.id,
          scenePos: segRes.position,
          headingAngle: heading,
          isPursuing: false,
          isArrived: false,
        });
        continue;
      }
    }

    // Default baseline position
    result.set(fielder.id, {
      id: fielder.id,
      scenePos: startPos,
      headingAngle: 0.0,
      isPursuing: false,
      isArrived: false,
    });
  }

  // Deterministic lightweight XZ separation so two fielders never overlap/clip
  if (activeTargetStatcast) {
    applyFielderSeparation(result, activeId, cutoff?.fielderId ?? null, covers);
  }

  return result;
}

const DEFAULT_MIN_FIELDER_SEPARATION_FT = 3.0;

function applyFielderSeparation(
  states: Map<string, FielderRenderState>,
  activeId: string | null,
  cutoffId: string | null,
  covers: Map<string, ResolvedCoverInfo>,
  minSeparationFt: number = DEFAULT_MIN_FIELDER_SEPARATION_FT,
): void {
  const priorityOf = (id: string): number => {
    if (id === activeId) return 0;
    if (id === cutoffId) return 1;
    if (covers.has(id)) return 2;
    return 3;
  };
  const entries = Array.from(states.values()).sort((a, b) => {
    const pDiff = priorityOf(a.id) - priorityOf(b.id);
    return pDiff !== 0 ? pDiff : a.id.localeCompare(b.id);
  });

  for (let i = 0; i < entries.length; i += 1) {
    const a = entries[i];
    const pA = priorityOf(a.id);
    for (let j = i + 1; j < entries.length; j += 1) {
      const b = entries[j];
      const pB = priorityOf(b.id);
      const dx = b.scenePos[0] - a.scenePos[0];
      const dz = b.scenePos[2] - a.scenePos[2];
      const dist = Math.hypot(dx, dz);
      if (dist >= minSeparationFt) continue;

      const overlap = minSeparationFt - dist;
      const ux = dist > 1e-4 ? dx / dist : 1.0;
      const uz = dist > 1e-4 ? dz / dist : 0.0;
      if (pA < pB) {
        b.scenePos = [b.scenePos[0] + ux * overlap, b.scenePos[1], b.scenePos[2] + uz * overlap];
      } else {
        const half = overlap * 0.5;
        a.scenePos = [a.scenePos[0] - ux * half, a.scenePos[1], a.scenePos[2] - uz * half];
        b.scenePos = [b.scenePos[0] + ux * half, b.scenePos[1], b.scenePos[2] + uz * half];
      }
    }
  }
}

