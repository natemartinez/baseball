import { BATTERS_BOX_LEFT_POS, BATTERS_BOX_RIGHT_POS } from './fieldGeometry';
import { DEFAULT_BAT_SPEC, aimPivot } from './battingMath';

export type BatterSide = 'L' | 'R';

export const BATTER_MODEL_SCALE = 0.72;

export const BATTER_COLORS = {
  jersey: '#F8FAFC',
  sleeves: '#1E3A8A',
  skin: '#E2E8F0',
  helmet: '#1E3A8A',
} as const;

/** Local-space grip point relative to the batter model before placement rotation. */
const GRIP_LOCAL_X = 0.30;
const GRIP_LOCAL_Z = 1.15;
const GRIP_LOCAL_Y = 2.5 / BATTER_MODEL_SCALE;

const REST_BAT_PIVOT_R = aimPivot({ x: 0, y: 2.5, z: 0 }, DEFAULT_BAT_SPEC);

export const BATTER_MESH_DIMENSIONS = {
  torso: {
    radiusTop: 0.52,
    radiusBottom: 0.62,
    height: 4.8,
    radialSegments: 10,
    position: [0, 2.4, 0] as [number, number, number],
  },
  head: {
    radius: 0.42,
    widthSegments: 12,
    heightSegments: 12,
    position: [0, 5.18, 0] as [number, number, number],
  },
  neck: {
    radiusTop: 0.24,
    radiusBottom: 0.3,
    height: 0.5,
    radialSegments: 10,
    position: [0, 4.98, 0] as [number, number, number],
  },
  helmet: {
    radius: 0.47,
    widthSegments: 12,
    heightSegments: 8,
    thetaLength: Math.PI * 0.55,
    position: [0, 5.22, 0] as [number, number, number],
  },
  visor: {
    size: [0.5, 0.07, 0.36] as [number, number, number],
    position: [0, 5.28, 0.41] as [number, number, number],
    rotation: [0.15, 0, 0] as [number, number, number],
  },
  arm: {
    radius: 0.16,
    radialSegments: 8,
  },
  hand: {
    radius: 0.17,
    widthSegments: 8,
    heightSegments: 8,
  },
  shoulders: [
    [-0.52, 4.05, 0.05],
    [0.52, 4.05, 0.05],
  ] as [number, number, number][],
} as const;

export interface BatterPlacement {
  side: BatterSide;
  position: [number, number, number];
  rotationY: number;
  box: 'LEFT' | 'RIGHT';
  /** Local-space grip center; transformed by placement + scale it lands on the bat pivot. */
  gripLocal: [number, number, number];
  /** Stacked two-hand grip points in local model space. */
  handPositions: [number, number, number][];
}

export function batterLocalToWorld(
  placement: BatterPlacement,
  local: [number, number, number] | { x: number; y: number; z: number },
): { x: number; y: number; z: number } {
  const lx = (Array.isArray(local) ? local[0] : local.x) * BATTER_MODEL_SCALE;
  const ly = (Array.isArray(local) ? local[1] : local.y) * BATTER_MODEL_SCALE;
  const lz = (Array.isArray(local) ? local[2] : local.z) * BATTER_MODEL_SCALE;
  const cos = Math.cos(placement.rotationY);
  const sin = Math.sin(placement.rotationY);
  return {
    x: placement.position[0] + lx * cos + lz * sin,
    y: placement.position[1] + ly,
    z: placement.position[2] - lx * sin + lz * cos,
  };
}

export function resolveBatterStanceHandle(placement: BatterPlacement): { x: number; y: number; z: number } {
  return batterLocalToWorld(placement, placement.gripLocal);
}

export function resolveBatterHelmetCenter(placement: BatterPlacement): { x: number; y: number; z: number } {
  return batterLocalToWorld(placement, BATTER_MESH_DIMENSIONS.helmet.position);
}

export function resolveBatterHelmetRadius(): number {
  return BATTER_MESH_DIMENSIONS.helmet.radius * BATTER_MODEL_SCALE;
}

export function resolveBatterWorldHands(placement: BatterPlacement): {
  bottomHand: { x: number; y: number; z: number };
  topHand: { x: number; y: number; z: number };
} {
  const bottom = batterLocalToWorld(placement, placement.gripLocal);
  const top = batterLocalToWorld(placement, placement.handPositions[1]);
  return { bottomHand: bottom, topHand: top };
}

/**
 * Right-handed batters stand in the left batter's box (-x, third-base side)
 * and face home plate (+x). Left-handed batters mirror to the right box (+x).
 * The stance anchor is offset slightly toward the plate/back of the box so the
 * grip lines up with the default bat handle pivot.
 */
/** World yaw that points the batter's head/cap forward axis toward the pitcher (-Z). */
export const BATTER_HEAD_FACING_YAW = Math.PI;

export function resolveBatterHeadLocalYaw(
  placement: BatterPlacement,
  torsoYaw = 0,
): number {
  return BATTER_HEAD_FACING_YAW - placement.rotationY - torsoYaw;
}

export function resolveBatterPlacement(side?: BatterSide | null): BatterPlacement {
  const resolvedSide: BatterSide = side === 'L' ? 'L' : 'R';
  const boxPos =
    resolvedSide === 'R' ? BATTERS_BOX_LEFT_POS : BATTERS_BOX_RIGHT_POS;
  const rotationY = resolvedSide === 'R' ? Math.PI / 2 : -Math.PI / 2;
  const sign = resolvedSide === 'R' ? 1 : -1;
  const localX = resolvedSide === 'R' ? -GRIP_LOCAL_X : GRIP_LOCAL_X;
  const handle = resolvedSide === 'R'
    ? REST_BAT_PIVOT_R
    : { ...REST_BAT_PIVOT_R, x: -REST_BAT_PIVOT_R.x };
  const stanceX = handle.x - sign * GRIP_LOCAL_Z * BATTER_MODEL_SCALE;
  const stanceZ = handle.z + sign * localX * BATTER_MODEL_SCALE;
  const gripLocal: [number, number, number] = [
    localX,
    GRIP_LOCAL_Y,
    GRIP_LOCAL_Z,
  ];
  const handPositions: [number, number, number][] = [
    [gripLocal[0] - 0.08, gripLocal[1] + 0.06, gripLocal[2] - 0.03],
    [gripLocal[0] + 0.08, gripLocal[1] - 0.06, gripLocal[2] + 0.03],
  ];

  return {
    side: resolvedSide,
    position: [stanceX, 0, stanceZ],
    rotationY,
    box: resolvedSide === 'R' ? 'LEFT' : 'RIGHT',
    gripLocal,
    handPositions,
  };
}
