/**
 * Shared pitch-flight path used by the visual pitch ball and backend Bat solver.
 *
 * Horizontal position is linear-to-target plus pfx·u^b, vertical is gravity
 * plus IVB·u^b, and depth is linear to the plate, where u = t / flightTime and
 * b = breakPower (default 2.0 = classic quadratic). `pfx[0]` is already
 * resolved into scene-space X for the pitcher's hand. Because u^b = 1 at the
 * plate, the endpoint stays exact for every break power.
 */
const GRAVITY = 32.174;
const DEFAULT_BREAK_POWER = 2.0;
const MIN_BREAK_POWER = 2.0;
const MAX_BREAK_POWER = 4.0;

export interface PitchPathPoint {
  x: number;
  y: number;
  z: number;
}

export interface PitchPath {
  release: [number, number, number];
  plate: [number, number, number];
  /** Total break in feet: [horizontal, induced vertical]. */
  pfx: [number, number];
  flightTime: number;
  /** Late-break exponent for the pfx term; defaults to 2.0. */
  breakPower?: number;
}

export function normalizeBreakPower(value?: number): number {
  if (typeof value !== 'number' || !Number.isFinite(value)) {
    return DEFAULT_BREAK_POWER;
  }
  return Math.max(MIN_BREAK_POWER, Math.min(MAX_BREAK_POWER, value));
}

function durationOf(path: PitchPath): number {
  return Math.max(path.flightTime, 0.01);
}

function initialVerticalVelocity(path: PitchPath): number {
  const duration = durationOf(path);
  const baselineY = path.plate[1] - path.pfx[1];
  return (
    (baselineY - path.release[1] + 0.5 * GRAVITY * duration * duration) /
    duration
  );
}

export function pitchPointAt(timeSeconds: number, path: PitchPath): PitchPathPoint {
  const duration = durationOf(path);
  const u = Math.max(0, Math.min(1, timeSeconds / duration));
  const t = Math.max(0, Math.min(duration, timeSeconds));
  const targetX = path.plate[0] - path.pfx[0];
  const initialVy = initialVerticalVelocity(path);
  const breakPower = normalizeBreakPower(path.breakPower);
  const breakU = Math.pow(u, breakPower);

  return {
    x: path.release[0] + (targetX - path.release[0]) * u + path.pfx[0] * breakU,
    y:
      path.release[1] +
      initialVy * t -
      0.5 * GRAVITY * t * t +
      path.pfx[1] * breakU,
    z: path.release[2] + (path.plate[2] - path.release[2]) * u,
  };
}

export function pitchVelocityAt(
  timeSeconds: number,
  path: PitchPath,
): PitchPathPoint {
  const duration = durationOf(path);
  const u = Math.max(0, Math.min(1, timeSeconds / duration));
  const t = Math.max(0, Math.min(duration, timeSeconds));
  const targetX = path.plate[0] - path.pfx[0];
  const initialVy = initialVerticalVelocity(path);
  const breakPower = normalizeBreakPower(path.breakPower);
  const breakVelocity = breakPower * Math.pow(u, breakPower - 1);

  return {
    x:
      (targetX - path.release[0]) / duration +
      (breakVelocity * path.pfx[0]) / duration,
    y:
      initialVy -
      GRAVITY * t +
      (breakVelocity * path.pfx[1]) / duration,
    z: (path.plate[2] - path.release[2]) / duration,
  };
}

export function pitchAcceleration(
  path: PitchPath,
  timeSeconds = 0,
): PitchPathPoint {
  const duration = durationOf(path);
  const u = Math.max(
    0,
    Math.min(1, timeSeconds / Math.max(path.flightTime, 0.01)),
  );
  const breakPower = normalizeBreakPower(path.breakPower);
  const breakAcceleration =
    breakPower *
    (breakPower - 1) *
    Math.pow(u, breakPower - 2);

  return {
    x: (breakAcceleration * path.pfx[0]) / (duration * duration),
    y:
      -GRAVITY +
      (breakAcceleration * path.pfx[1]) / (duration * duration),
    z: 0,
  };
}
