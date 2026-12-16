import type { BatSection, BatSpec, CpuSwingPlan } from '../../types/api';

export type { BatSection, BatSpec } from '../../types/api';

/**
 * Pure visual bat geometry for interactive swings and CPU replays.
 *
 * Scene units are feet. The bat extends along +X for right-handed batters
 * and -X for left-handed batters with its origin at the handle/pivot. A
 * positive yaw rotates the barrel forward toward the pitcher.
 */
export interface Vec3 {
  x: number;
  y: number;
  z: number;
}

export const BALL_RADIUS_FT = 0.121;
export const BAT_LENGTH_FT = 2.75;
export const BAT_SWEET_SPOT_FT = 2.15;
export const BAT_CONTACT_ANGLE_RAD = (20 * Math.PI) / 180;
/** Sweep to contact, hold through the plate window, then follow through. */
export const SWING_SWEEP_S = 0.05;
export const SWING_DWELL_S = 0.08;
export const SWING_FOLLOW_S = 0.05;
export const ARRIVAL_GRACE_MS = 85;
export const SWING_DURATION_S =
  SWING_SWEEP_S + SWING_DWELL_S + SWING_FOLLOW_S;
export const SWING_SPAN_MIN_RAD = 2.4;
export const SWING_SPAN_MAX_RAD = 4.0;
export const CHARGE_MS = 280;

/**
 * Realistic bat taper shared by the rendered meshes.
 */
export const BAT_SECTIONS: BatSection[] = [
  { offset: 0.0, length: 0.55, radiusStart: 0.038, radiusEnd: 0.038 },
  { offset: 0.55, length: 0.6, radiusStart: 0.038, radiusEnd: 0.095 },
  { offset: 1.15, length: 1.3, radiusStart: 0.095, radiusEnd: 0.095 },
  { offset: 2.45, length: 0.3, radiusStart: 0.095, radiusEnd: 0.085 },
];

export const DEFAULT_BAT_SPEC: BatSpec = {
  batter_side: 'R',
  bat_length_ft: BAT_LENGTH_FT,
  sweet_spot_ft: BAT_SWEET_SPOT_FT,
  contact_angle_rad: BAT_CONTACT_ANGLE_RAD,
  swing_speed_factor: 1.0,
  sweep_s: SWING_SWEEP_S,
  dwell_s: SWING_DWELL_S,
  follow_s: SWING_FOLLOW_S,
  sections: BAT_SECTIONS,
};

export function clamp(value: number, low: number, high: number): number {
  return Math.max(low, Math.min(high, value));
}

/** Resolves a batter's effective bat side from handedness and pitcher hand. */
export function resolveBatterSide(
  handedness?: string | null,
  pitcherHand?: string | null,
): 'L' | 'R' {
  const hand = String(handedness ?? 'R').trim().toUpperCase();
  if (hand.startsWith('L')) return 'L';
  if (hand.startsWith('S')) {
    return String(pitcherHand ?? 'R').trim().toUpperCase().startsWith('L') ? 'R' : 'L';
  }
  return 'R';
}

function sideSign(side: 'L' | 'R' = 'R'): number {
  return side === 'L' ? -1 : 1;
}

/** Unit vector along the bat axis from handle to barrel for the given batter side. */
export function batAxisDirection(yaw: number, side: 'L' | 'R' = 'R'): Vec3 {
  return { x: sideSign(side) * Math.cos(yaw), y: 0, z: -Math.sin(yaw) };
}

/** World-space point along the bat at `offsetFt` from `pivot`. */
export function batAxisPoint(
  pivot: Vec3,
  yaw: number,
  offsetFt: number,
  side: 'L' | 'R' = 'R',
): Vec3 {
  const dir = batAxisDirection(yaw, side);
  return {
    x: pivot.x + dir.x * offsetFt,
    y: pivot.y,
    z: pivot.z + dir.z * offsetFt,
  };
}

/** Pivot so the sweet spot crosses `aim` at `yaw` (defaulting to contact yaw). */
export function aimPivot(
  aim: Vec3,
  spec: BatSpec = DEFAULT_BAT_SPEC,
  yaw = spec.contact_angle_rad,
): Vec3 {
  const dir = batAxisDirection(yaw, spec.batter_side);
  return {
    x: aim.x - dir.x * spec.sweet_spot_ft,
    y: aim.y,
    z: aim.z - dir.z * spec.sweet_spot_ft,
  };
}

export function swingSpan(charge: number): number {
  return SWING_SPAN_MIN_RAD + clamp(charge, 0, 1) * (SWING_SPAN_MAX_RAD - SWING_SPAN_MIN_RAD);
}

/** Total visual swing duration in seconds derived from `BatSpec`. */
export function swingDurationS(spec: BatSpec = DEFAULT_BAT_SPEC): number {
  return spec.sweep_s + spec.dwell_s + spec.follow_s;
}

/** Total visual swing duration in milliseconds derived from `BatSpec`. */
export function swingDurationMs(spec: BatSpec = DEFAULT_BAT_SPEC): number {
  return Math.round(swingDurationS(spec) * 1000);
}

/** Yaw at normalized swing progress [0,1]; the sweet spot dwells at contact. */
export function swingYawAt(
  progress: number,
  charge: number,
  spec: BatSpec = DEFAULT_BAT_SPEC,
): number {
  const span = swingSpan(charge);
  const half = span / 2;
  const total = Math.max(1e-6, swingDurationS(spec));
  const t = clamp(progress, 0, 1) * total;

  if (t < spec.sweep_s) {
    return (
      spec.contact_angle_rad -
      half +
      half * (t / Math.max(1e-6, spec.sweep_s))
    );
  }
  if (t < spec.sweep_s + spec.dwell_s) {
    return spec.contact_angle_rad;
  }
  const followT =
    (t - spec.sweep_s - spec.dwell_s) / Math.max(1e-6, spec.follow_s);
  return spec.contact_angle_rad + half * clamp(followT, 0, 1);
}

export interface CpuBatPose {
  pivot: Vec3;
  yaw: number;
  swinging: boolean;
}

/**
 * Compute human timing offset (ms) relative to ideal plate crossing, where 0ms
 * means mid-dwell aligns with `pitchStartMs + flightTimeMs`.
 */
export function computeHumanTimingOffsetMs(
  swingStartMs: number,
  pitchStartMs: number,
  flightTimeMs: number,
  spec: BatSpec = DEFAULT_BAT_SPEC,
): number {
  const midDwellMs = spec.sweep_s * 1000 + (spec.dwell_s * 1000) / 2;
  return swingStartMs + midDwellMs - (pitchStartMs + flightTimeMs);
}

/**
 * Compute the CPU bat pose at `elapsedMs` since pitch release for `plan`.
 */
export function computeCpuBatPose(
  elapsedMs: number,
  flightTimeMs: number,
  plan: CpuSwingPlan,
  spec: BatSpec = DEFAULT_BAT_SPEC,
): CpuBatPose {
  const aim: Vec3 = { x: plan.aim_x, y: plan.aim_y, z: 0 };
  const pivot = aimPivot(aim, spec);

  if (!plan.should_swing) {
    return { pivot, yaw: spec.contact_angle_rad, swinging: false };
  }

  const sweepMs = spec.sweep_s * 1000;
  const dwellMs = spec.dwell_s * 1000;
  const totalMs = Math.max(1e-6, swingDurationS(spec) * 1000);
  const swingStartMs = flightTimeMs + plan.timing_offset_ms - (sweepMs + dwellMs / 2);

  if (elapsedMs < swingStartMs) {
    return { pivot, yaw: spec.contact_angle_rad, swinging: false };
  }
  if (elapsedMs > swingStartMs + totalMs) {
    return {
      pivot,
      yaw: swingYawAt(1, plan.charge, spec),
      swinging: false,
    };
  }

  const progress = clamp((elapsedMs - swingStartMs) / totalMs, 0, 1);
  return {
    pivot,
    yaw: swingYawAt(progress, plan.charge, spec),
    swinging: true,
  };
}

/**
 * Compute how long `PitchVisualizer` should wait before firing `onComplete`:
 * - In `BATTING` mode, adds `ARRIVAL_GRACE_MS` so late human swings are accepted.
 * - In `PITCHING` mode with an active `cpuSwingPlan`, waits for the CPU swing
 *   follow-through to complete on screen.
 */
export function computePitchCompletionS(
  flightTimeS: number,
  options: {
    isBatting?: boolean;
    cpuSwingPlan?: CpuSwingPlan | null;
    batSpec?: BatSpec | null;
  } = {},
): number {
  const duration = Math.max(flightTimeS, 0.01);
  if (options.isBatting) {
    return duration + ARRIVAL_GRACE_MS / 1000;
  }
  const plan = options.cpuSwingPlan;
  if (plan?.should_swing) {
    const spec = options.batSpec ?? DEFAULT_BAT_SPEC;
    const timingS = (plan.timing_offset_ms ?? 0) / 1000;
    const swingEndS = duration + timingS + spec.dwell_s / 2 + spec.follow_s;
    return Math.max(duration, swingEndS);
  }
  return duration;
}
