import { FIELDERS, FIELDING_ZONES, type Fielder, type FieldingZoneDef } from '../../services/fielders';
import type { BattedBallSample, TrajectoryEvent } from '../../types/api';
import { sampleBattedBallTrajectory } from './battedBallTrajectory';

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

  const vCap = Math.max(0.1, seg.maxSprintFps * seg.effortFactor);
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

function getZoneMarginFt(fielderId: string, isGrounder?: boolean): number {
  const isOutfielder = fielderId === 'LF' || fielderId === 'CF' || fielderId === 'RF';
  if (isOutfielder) {
    return 25.0;
  }
  if (isGrounder) {
    return fielderId === 'C' || fielderId === 'P' ? 0.0 : 8.0;
  }
  return 0.0;
}

function isPointInZone(
  x: number,
  y: number,
  zone: FieldingZoneDef,
  marginFt: number,
): boolean {
  const m = Math.max(0.0, marginFt);
  if (zone.xMin !== null && x < zone.xMin - m) return false;
  if (zone.xMax !== null && x > zone.xMax + m) return false;
  if (zone.yMin !== null && y < zone.yMin - m) return false;
  if (zone.yMax !== null && y > zone.yMax + m) return false;
  return true;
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
    if (isPointInZone(px, py, zone, marginFt)) {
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
 * Computes positions for all 8 defensive fielders:
 * - Active fielder executes pursuit path toward targetStatcast.
 * - Non-active fielders shade towards the ball path for backup and cutoff alignment.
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
  } = params;

  const result = new Map<string, FielderRenderState>();

  for (const fielder of FIELDERS) {
    const fielderSprintFps = fielderSprintSpeedsFps?.[fielder.id] ?? null;
    if (
      activeFielderId &&
      fielder.id === activeFielderId &&
      activeTargetStatcast
    ) {
      const start: [number, number] = activeStartStatcast
        ? [activeStartStatcast[0], activeStartStatcast[1]]
        : [fielder.x, fielder.y];

      if (isFielded === false) {
        const startX = start[0];
        const startY = start[1];
        const dx = activeTargetStatcast[0] - startX;
        const dy = activeTargetStatcast[1] - startY;
        const totalDist = Math.hypot(dx, dy);

        const speed = Math.max(15.0, chaseSpeedFps ?? fielderSprintFps ?? 27.0);
        const effReaction = Math.min(reactionDelay, Math.max(0.05, totalDuration) * 0.5);
        const dist = Math.min(totalDist, speed * Math.max(0.0, elapsedTime - effReaction));
        const ratio = totalDist >= 1e-6 ? dist / totalDist : 0.0;
        const curX = startX + dx * ratio;
        const curY = startY + dy * ratio;

        const distScene = Math.hypot(dx, -dy);
        const headingAngle = distScene >= 0.1 ? Math.atan2(dx, -dy) : 0.0;
        const scenePos = statcastToScene(curX, curY, 0.0);

        result.set(fielder.id, {
          id: fielder.id,
          scenePos,
          glovePos: scenePos,
          headingAngle,
          isPursuing: true,
          isArrived: false,
        });
      } else {
        const pursuit = computeFielderPursuit({
          startStatcast: start,
          targetStatcast: activeTargetStatcast,
          elapsedTime,
          totalDuration,
          reactionDelay,
          baseSprintFps: fielderSprintFps ?? 27.0,
          isGroundBall: Boolean(isGrounder),
          telemetry: {
            chaseSpeedFps,
            catchType: fieldingType,
            reactionDelaySec,
            directionAngleDeg,
          },
        });

        result.set(fielder.id, {
          id: fielder.id,
          scenePos: pursuit.currentScenePos,
          glovePos: pursuit.gloveScenePos,
          headingAngle: pursuit.headingAngle,
          isPursuing: true,
          isArrived: pursuit.isArrived,
          phase: pursuit.phase,
        });
      }
    } else {
      // Off-ball fielder shading / backup toward play
      if (activeTargetStatcast) {
        const targetX = activeTargetStatcast[0];
        const targetY = activeTargetStatcast[1];
        const isOutfielder = fielder.id === 'LF' || fielder.id === 'CF' || fielder.id === 'RF';

        let destX = targetX;
        let destY = targetY;
        let maxTravel = 0;
        let moveSpeed = 3.5;
        let maxMoveDuration: number | null = null;

        const targetR = Math.hypot(targetX, targetY);

        const maxSprint = fielderSprintFps ?? chaseSpeedFps ?? 28.0;
        const effDuration = Math.max(0.05, totalDuration);
        const baseReact = Math.min(reactionDelay, effDuration * 0.4);
        const secondaryReact = baseReact + 0.08;

        const isFirstBasemanCovering =
          Boolean(isGrounder) &&
          fielder.id === '1B' &&
          (activeFielderId === '3B' ||
            activeFielderId === 'SS' ||
            activeFielderId === '2B' ||
            activeFielderId === 'P');
        const isPitcherCoveringFirst =
          Boolean(isGrounder) && fielder.id === 'P' && activeFielderId === '1B';
        const isShortstopCoveringSecond =
          Boolean(isGrounder) &&
          fielder.id === 'SS' &&
          (activeFielderId === '1B' || activeFielderId === '2B');
        const isSecondBasemanCoveringSecond =
          Boolean(isGrounder) &&
          fielder.id === '2B' &&
          (activeFielderId === '3B' || activeFielderId === 'SS');
        const isThirdBasemanDepthCutoff =
          Boolean(isGrounder) &&
          fielder.id === '3B' &&
          activeFielderId === 'SS';

        if (isFirstBasemanCovering || isPitcherCoveringFirst) {
          const bagPos: [number, number, number] = [63.64, 0.0, -63.64];
          const startPos = statcastToScene(fielder.x, fielder.y, 0.0);
          const segRes = evaluateFielderSegment(
            {
              startPos,
              targetPos: bagPos,
              startTime: 0.0,
              reactionDelay: secondaryReact,
              maxSprintFps: maxSprint,
              effortFactor: 0.88,
            },
            elapsedTime,
          );
          const hdx = bagPos[0] - startPos[0];
          const hdz = bagPos[2] - startPos[2];
          result.set(fielder.id, {
            id: fielder.id,
            scenePos: segRes.position,
            headingAngle: Math.hypot(hdx, hdz) >= 0.1 ? Math.atan2(hdx, hdz) : 0.0,
            isPursuing: false,
            isArrived: segRes.arrived,
          });
          continue;
        }

        if (isShortstopCoveringSecond || isSecondBasemanCoveringSecond) {
          const bagPos: [number, number, number] = [0.0, 0.0, -127.28];
          const startPos = statcastToScene(fielder.x, fielder.y, 0.0);
          const segRes = evaluateFielderSegment(
            {
              startPos,
              targetPos: bagPos,
              startTime: 0.0,
              reactionDelay: secondaryReact,
              maxSprintFps: maxSprint,
              effortFactor: 0.88,
            },
            elapsedTime,
          );
          const hdx = bagPos[0] - startPos[0];
          const hdz = bagPos[2] - startPos[2];
          result.set(fielder.id, {
            id: fielder.id,
            scenePos: segRes.position,
            headingAngle: Math.hypot(hdx, hdz) >= 0.1 ? Math.atan2(hdx, hdz) : 0.0,
            isPursuing: false,
            isArrived: segRes.arrived,
          });
          continue;
        }

        if (isThirdBasemanDepthCutoff) {
          const startPos = statcastToScene(fielder.x, fielder.y, 0.0);
          const shadePos: [number, number, number] = [-52.0, 0.0, -86.0];
          const bagPos: [number, number, number] = [-63.64, 0.0, -63.64];
          const tCutoff = findTimeBallCrossesDepth(samples, targetX, targetY, effDuration, 84.0, events);
          const leg1: KinematicSegment = {
            startPos,
            targetPos: shadePos,
            startTime: 0.0,
            reactionDelay: secondaryReact,
            maxSprintFps: maxSprint,
            effortFactor: 0.50,
          };
          if (elapsedTime <= tCutoff) {
            const segRes = evaluateFielderSegment(leg1, elapsedTime);
            const hdx = shadePos[0] - startPos[0];
            const hdz = shadePos[2] - startPos[2];
            result.set(fielder.id, {
              id: fielder.id,
              scenePos: segRes.position,
              headingAngle: Math.hypot(hdx, hdz) >= 0.1 ? Math.atan2(hdx, hdz) : 0.0,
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
              },
              elapsedTime,
            );
            const hdx = bagPos[0] - pivot.position[0];
            const hdz = bagPos[2] - pivot.position[2];
            result.set(fielder.id, {
              id: fielder.id,
              scenePos: segRes.position,
              headingAngle: Math.hypot(hdx, hdz) >= 0.1 ? Math.atan2(hdx, hdz) : 0.0,
              isPursuing: false,
              isArrived: segRes.arrived,
            });
          }
          continue;
        }

        let usedInfieldChase = false;
        {
          const fielderZone = FIELDING_ZONES.find((z) => z.id === fielder.id);
          const marginFt = getZoneMarginFt(fielder.id, isGrounder);
          const zoneHit =
            fielderZone && targetR >= 1.0
              ? analyzeZoneTrajectory(samples, targetX, targetY, totalDuration, fielderZone, marginFt, events)
              : { enters: false, aimX: targetX, aimY: targetY, tExit: 0.0 };

          const activeIsOutfielder =
            activeFielderId === 'LF' || activeFielderId === 'CF' || activeFielderId === 'RF';
          const skipInfieldFlyChase =
            !isGrounder && isFielded === true && Boolean(activeFielderId) && !activeIsOutfielder;

          if (
            zoneHit.enters &&
            !isOutfielder &&
            fielder.id !== 'P' &&
            !skipInfieldFlyChase &&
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
            moveSpeed = isFielded === false ? 0.80 * maxSprint : 8.0;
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
              moveSpeed = 0.60 * (fielderSprintFps ?? chaseSpeedFps ?? 27.0);
            } else {
              // Caught fly ball: neighboring outfielders jog/shade naturally toward backup
              maxTravel = 14.0;
              moveSpeed = 8.0;
            }
          } else {
            // Subtle, realistic anticipation steps (max 1.0 - 3.5 ft) at walking pace
            maxTravel = isOutfielder ? 3.5 : (fielder.id === 'P' ? 1.0 : 2.0);
            moveSpeed = 3.5;
          }
        }

        const dx = destX - fielder.x;
        const dy = destY - fielder.y;
        const dist = Math.hypot(dx, dy);

        if (dist >= 1.0) {
          const unitX = dx / dist;
          const unitY = dy / dist;

          const effDuration = Math.max(0.05, totalDuration);
          const effReaction = Math.min(reactionDelay, effDuration * 0.4);
          const rawDtMove = Math.max(0.0, elapsedTime - effReaction);
          const dtMove = maxMoveDuration !== null ? Math.min(rawDtMove, maxMoveDuration) : rawDtMove;
          const targetTravel = Math.min(dist, maxTravel);
          const travelTime = targetTravel / Math.max(1e-3, moveSpeed);
          const uMove = travelTime > 0.0 ? Math.min(1.0, dtMove / travelTime) : 1.0;
          // Smooth acceleration & deceleration so backup fielders don't snap or stop abruptly
          const easedMove = uMove * uMove * (3.0 - 2.0 * uMove);
          const currentTravel = targetTravel * easedMove;

          const movedX = fielder.x + currentTravel * unitX;
          const movedY = fielder.y + currentTravel * unitY;
          const heading = Math.atan2(unitX, -unitY);

          result.set(fielder.id, {
            id: fielder.id,
            scenePos: statcastToScene(movedX, movedY, 0.0),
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
        scenePos: statcastToScene(fielder.x, fielder.y, 0.0),
        headingAngle: 0.0,
        isPursuing: false,
        isArrived: false,
      });
    }
  }

  return result;
}

