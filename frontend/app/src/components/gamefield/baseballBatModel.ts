import { BAT_LENGTH_FT } from './battingMath';

export interface BaseballBatFit {
  scale: number;
  offsetY: number;
  lengthFt: number;
}

/**
 * Measured bounds of frontend/app/assets/baseball-bat.glb.
 * The model's handle/knob sits at min Y and the barrel at max Y.
 */
export const BASEBALL_BAT_MODEL_BOUNDS = {
  min: [
    -0.08028999716043472,
    -0.9518600106239319,
    -0.07575300335884094,
  ] as const,
  max: [0.07782299816608429, 0.9522950053215027, 0.0758809968829155] as const,
} as const;

/**
 * Uniformly scales the GLB to the active bat length and translates it so the
 * knob lands on the bat group's handle pivot, extending along +Y to the barrel.
 */
export function resolveBaseballBatFit(lengthFt = BAT_LENGTH_FT): BaseballBatFit {
  const bounds = BASEBALL_BAT_MODEL_BOUNDS;
  const modelLength = bounds.max[1] - bounds.min[1];
  const scale = lengthFt / modelLength;
  return {
    scale,
    offsetY: -bounds.min[1] * scale,
    lengthFt,
  };
}
