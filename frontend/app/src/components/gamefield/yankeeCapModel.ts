export interface HeadMeasurements {
  radius: number;
  position: readonly [number, number, number];
}

export interface YankeeCapFit {
  position: [number, number, number];
  scale: number;
  scaleY: number;
}

/**
 * Measured bounds of frontend/app/assets/yankee-cap.glb (optimized).
 * Used to derive the fit from the avatar head instead of a hard-coded scale.
 */
export const YANKEE_CAP_MODEL_BOUNDS = {
  min: [-0.5978559851646423, -0.4633980095386505, -0.9516699910163879] as const,
  max: [0.5973079800605774, 0.463701993227005, 0.952675998210907] as const,
  /** Center of the cap crown (not the brim) in model Z. */
  crownCenterZ: -0.24,
} as const;

/** Cap outer width relative to the avatar head diameter. */
export const YANKEE_CAP_HEAD_WIDTH_RATIO = 1.01;

/** Overall cap multiplier so the hat reads visibly smaller than the head sphere. */
export const YANKEE_CAP_OVERALL_SCALE = 0.90;

/** Kept for compatibility; Y placement is anchored from the rim below. */
export const YANKEE_CAP_TOP_CLEARANCE_RATIO = 1.07;

/** Keeps the cap's lower rim/brim anchored over the brow while the crown grows upward. */
export const YANKEE_CAP_RIM_ANCHOR_RATIO = 0.2944;

/** Lower-profile crown above the anchored rim. */
export const YANKEE_CAP_HEIGHT_SCALE = 0.82;

export const DEFAULT_PLAYER_HEAD: HeadMeasurements = {
  radius: 0.42,
  position: [0, 5.18, 0],
};

/**
 * Derives scale and position purely from the avatar's head measurements so the
 * cap stays properly fitted if head size/position changes.
 */
export function resolveYankeeCapFit(head: HeadMeasurements): YankeeCapFit {
  const bounds = YANKEE_CAP_MODEL_BOUNDS;
  const modelWidth = bounds.max[0] - bounds.min[0];
  const headDiameter = head.radius * 2;
  const baseScale = (headDiameter * YANKEE_CAP_HEAD_WIDTH_RATIO) / modelWidth;
  const scale = baseScale * YANKEE_CAP_OVERALL_SCALE;
  const scaleY = scale * YANKEE_CAP_HEIGHT_SCALE;
  const desiredRimY =
    head.position[1] +
    head.radius * YANKEE_CAP_RIM_ANCHOR_RATIO;
  const y = desiredRimY - bounds.min[1] * scaleY;
  const z = head.position[2] - bounds.crownCenterZ * scale;

  return {
    position: [head.position[0], y, z],
    scale,
    scaleY,
  };
}

/** Default fit for the shared player head (kept as a convenience export). */
export const YANKEE_CAP_FIT = resolveYankeeCapFit(DEFAULT_PLAYER_HEAD);
