import type { PitchAnimation } from '../../types/api';

export const BASEBALL_SPIN_ATLAS = {
  columns: 16,
  rows: 12,
  frameSize: 48,
  axisStepDeg: 30,
  /** Nominal frames per revolution; visual rate is derived from pitch RPM. */
  framesPerRevolution: 16,
} as const;

export const DEFAULT_PITCH_ANIMATION: PitchAnimation = {
  spin_axis_deg: 180,
  spin_axis: [-1, 0, 0],
  spin_rate_rpm: 2400,
  angular_velocity_rad_s: 2400 * 2 * Math.PI / 60,
};

export function normalizeSpinAxisDeg(deg: number): number {
  if (!Number.isFinite(deg)) return DEFAULT_PITCH_ANIMATION.spin_axis_deg;
  const wrapped = ((deg % 360) + 360) % 360;
  return Object.is(wrapped, -0) ? 0 : wrapped;
}

export function resolveSpinAxisRow(animation?: PitchAnimation | null): number {
  const deg = normalizeSpinAxisDeg(
    animation?.spin_axis_deg ?? DEFAULT_PITCH_ANIMATION.spin_axis_deg,
  );
  const row =
    Math.round(deg / BASEBALL_SPIN_ATLAS.axisStepDeg) %
    BASEBALL_SPIN_ATLAS.rows;
  return (row + BASEBALL_SPIN_ATLAS.rows) % BASEBALL_SPIN_ATLAS.rows;
}

export function resolveVisualSpinRevPerSec(
  animation?: PitchAnimation | null,
): number {
  const rpm = animation?.spin_rate_rpm ?? DEFAULT_PITCH_ANIMATION.spin_rate_rpm;
  if (!Number.isFinite(rpm) || rpm <= 0) return 0;
  // Single global visual scale: 1800-3000 RPM maps to ~1.3-2.1 rev/s for
  // legibility at 48px icons without changing direction.
  return Math.max(0.5, Math.min(2.25, rpm / 1400));
}

export function resolveVisualSpinFps(animation?: PitchAnimation | null): number {
  return (
    resolveVisualSpinRevPerSec(animation) * BASEBALL_SPIN_ATLAS.columns
  );
}

export function frameIndexForElapsed(
  animation: PitchAnimation | null | undefined,
  elapsedMs: number,
): number {
  const fps = resolveVisualSpinFps(animation);
  if (!Number.isFinite(elapsedMs) || fps <= 0) return 0;
  const frame = Math.floor((elapsedMs / 1000) * fps + 1e-9);
  return (
    ((frame % BASEBALL_SPIN_ATLAS.columns) + BASEBALL_SPIN_ATLAS.columns) %
    BASEBALL_SPIN_ATLAS.columns
  );
}

export function resolveSpinAnimationKey(
  animation?: PitchAnimation | null,
): string {
  const row = resolveSpinAxisRow(animation);
  const fps = Math.round(resolveVisualSpinFps(animation) * 10) / 10;
  return `row:${row}:fps:${fps}`;
}
