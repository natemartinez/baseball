import { FIELDERS } from '../../services/fielders';
import type { PitcherHand } from '../../services/pitchTrajectory';
import { FIELDER_MESH_DIMENSIONS, FIELDER_MODEL_SCALE } from './FielderLayer';

export const PITCHER_MODEL_SCALE = FIELDER_MODEL_SCALE;

/**
 * Local-space throwing-shoulder point on the shared fielder/pitcher figure.
 * In scene space the pitcher faces the behind-plate camera, so RHP throws from
 * -X (right shoulder on screen) and LHP mirrors to +X.
 */
export const PITCHER_THROWING_SHOULDER_LOCAL = {
  x: FIELDER_MESH_DIMENSIONS.torso.radiusTop,
  y: FIELDER_MESH_DIMENSIONS.torso.position[1] +
    FIELDER_MESH_DIMENSIONS.torso.height / 2 -
    0.75,
  z: 0.05,
} as const;

/** Scene-space release point on the pitcher's throwing shoulder at the mound. */
export function resolvePitcherThrowingShoulder(
  hand: PitcherHand,
): [number, number, number] {
  const pitcher = FIELDERS.find((fielder) => fielder.id === 'P') ?? {
    x: 0,
    y: 60.5,
  };
  const sideSign = hand === 'L' ? 1 : -1;
  return [
    pitcher.x +
      sideSign * PITCHER_THROWING_SHOULDER_LOCAL.x * PITCHER_MODEL_SCALE,
    PITCHER_THROWING_SHOULDER_LOCAL.y * PITCHER_MODEL_SCALE,
    -pitcher.y + PITCHER_THROWING_SHOULDER_LOCAL.z * PITCHER_MODEL_SCALE,
  ];
}
