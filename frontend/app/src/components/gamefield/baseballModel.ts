import type { PitchAnimation } from '../../types/api';

export interface BaseballFit {
  scale: number;
  offset: [number, number, number];
}

/**
 * Measured bounds of frontend/app/assets/baseball-runtime.glb.
 * The mesh is centered near the origin; fit normalizes center and radius.
 */
export const BASEBALL_MODEL_BOUNDS = {
  min: [
    -0.9526630640029907,
    -0.951919674873352,
    -0.9522961378097534,
  ] as const,
  max: [0.9518442749977112, 0.9511358141899109, 0.9522501826286316] as const,
} as const;

export const BASEBALL_MODEL_CENTER: [number, number, number] = [
  (BASEBALL_MODEL_BOUNDS.min[0] + BASEBALL_MODEL_BOUNDS.max[0]) / 2,
  (BASEBALL_MODEL_BOUNDS.min[1] + BASEBALL_MODEL_BOUNDS.max[1]) / 2,
  (BASEBALL_MODEL_BOUNDS.min[2] + BASEBALL_MODEL_BOUNDS.max[2]) / 2,
];

export const BASEBALL_MODEL_RADIUS = Math.max(
  (BASEBALL_MODEL_BOUNDS.max[0] - BASEBALL_MODEL_BOUNDS.min[0]) / 2,
  (BASEBALL_MODEL_BOUNDS.max[1] - BASEBALL_MODEL_BOUNDS.min[1]) / 2,
  (BASEBALL_MODEL_BOUNDS.max[2] - BASEBALL_MODEL_BOUNDS.min[2]) / 2,
);

/**
 * Uniform scale/offset so the runtime GLB is centered at the origin and its
 * outer radius matches the requested scene radius (visual spin pivots at center).
 */
export function resolveBaseballFit(radius: number): BaseballFit {
  const safeRadius = Number.isFinite(radius) && radius > 0 ? radius : 0.12;
  const scale = safeRadius / BASEBALL_MODEL_RADIUS;
  return {
    scale,
    offset: [
      -BASEBALL_MODEL_CENTER[0] * scale,
      -BASEBALL_MODEL_CENTER[1] * scale,
      -BASEBALL_MODEL_CENTER[2] * scale,
    ],
  };
}

export const DEFAULT_PITCH_SPIN_ANIMATION: PitchAnimation = {
  spin_axis_deg: 180,
  spin_axis: [-1, 0, 0],
  spin_rate_rpm: 2400,
  angular_velocity_rad_s: 2400 * 2 * Math.PI / 60,
};

/**
 * Shared visual angular speed (rad/s) for in-game 3D balls. Keeps spin visible
 * without strobing at 60fps while scaling from the pitch's physical RPM.
 */
export function resolveVisualSpinRadPerSec(
  animation?: PitchAnimation | null,
): number {
  const rpm = animation?.spin_rate_rpm ?? DEFAULT_PITCH_SPIN_ANIMATION.spin_rate_rpm;
  if (!Number.isFinite(rpm) || rpm <= 0) return 0;
  const revPerSec = Math.max(0.5, Math.min(2.25, rpm / 1400));
  return revPerSec * 2 * Math.PI;
}
