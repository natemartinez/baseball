import {
  BASE_1B_POS,
  BASE_2B_POS,
  BASE_3B_POS,
  HOME_PLATE_CIRCLE_POS,
} from './fieldGeometry';

export type BaseId = 'HOME' | 'FIRST' | 'SECOND' | 'THIRD';
export type Vec3Tuple = [number, number, number];

export interface RunnerPathPoint {
  x: number;
  y: number;
  z: number;
}

export interface RunnerPathSample {
  position: Vec3Tuple;
  headingRad: number;
  distance: number;
  progress: number;
  totalDistance: number;
  atEnd: boolean;
}

export interface RunnerPath {
  fromBase: BaseId;
  toBase: BaseId;
  loop: boolean;
  points: Vec3Tuple[];
  cumulativeLengths: number[];
  totalLength: number;
  sampleAt: (progress: number) => RunnerPathSample;
  sampleAtDistance: (distance: number) => RunnerPathSample;
}

export interface BuildRunnerPathOptions {
  fromBase: BaseId | string | null | undefined;
  toBase?: BaseId | string | null;
  startPoint?: Vec3Tuple;
  loop?: boolean;
  roundingRadius?: number;
}

export const FORWARD_BASE_ORDER: BaseId[] = ['HOME', 'FIRST', 'SECOND', 'THIRD'];

const HOME_GROUND_POINT: Vec3Tuple = [0, 0, 0];

export const BASE_ANCHOR_POSITIONS: Record<BaseId, Vec3Tuple> = {
  HOME: HOME_GROUND_POINT,
  FIRST: [BASE_1B_POS[0], BASE_1B_POS[1], BASE_1B_POS[2]],
  SECOND: [BASE_2B_POS[0], BASE_2B_POS[1], BASE_2B_POS[2]],
  THIRD: [BASE_3B_POS[0], BASE_3B_POS[1], BASE_3B_POS[2]],
};

export const RUNNER_STOP_OFFSET = 2.0;
export const DEFAULT_BAG_ROUNDING_RADIUS_FT = 3.5;

const BASE_ALIASES: Record<string, BaseId> = {
  HOME: 'HOME',
  H: 'HOME',
  PLATE: 'HOME',
  SCORE: 'HOME',
  FIRST: 'FIRST',
  FIRST_BASE: 'FIRST',
  '1B': 'FIRST',
  '1ST': 'FIRST',
  SECOND: 'SECOND',
  SECOND_BASE: 'SECOND',
  '2B': 'SECOND',
  '2ND': 'SECOND',
  THIRD: 'THIRD',
  THIRD_BASE: 'THIRD',
  '3B': 'THIRD',
  '3RD': 'THIRD',
};

export function normalizeBaseId(value: BaseId | string | null | undefined): BaseId {
  if (value == null) return 'HOME';
  const key = String(value).trim().toUpperCase().replace(/[\s-]+/g, '_');
  return BASE_ALIASES[key] ?? 'HOME';
}

export function baseIndex(base: BaseId | string | null | undefined): number {
  return FORWARD_BASE_ORDER.indexOf(normalizeBaseId(base));
}

function subtract(a: Vec3Tuple, b: Vec3Tuple): Vec3Tuple {
  return [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
}

function add(a: Vec3Tuple, b: Vec3Tuple): Vec3Tuple {
  return [a[0] + b[0], a[1] + b[1], a[2] + b[2]];
}

function scale(v: Vec3Tuple, factor: number): Vec3Tuple {
  return [v[0] * factor, v[1] * factor, v[2] * factor];
}

function lerp(a: Vec3Tuple, b: Vec3Tuple, t: number): Vec3Tuple {
  return [
    a[0] + (b[0] - a[0]) * t,
    a[1] + (b[1] - a[1]) * t,
    a[2] + (b[2] - a[2]) * t,
  ];
}

function horizontalDistance(a: Vec3Tuple, b: Vec3Tuple): number {
  return Math.hypot(b[0] - a[0], b[2] - a[2]);
}

function horizontalUnit(from: Vec3Tuple, to: Vec3Tuple): Vec3Tuple {
  const dx = to[0] - from[0];
  const dz = to[2] - from[2];
  const length = Math.hypot(dx, dz);
  if (length <= 1e-9) return [0, 0, 0];
  return [dx / length, 0, dz / length];
}

/**
 * Returns the ordered base legs for a forward move. A FIRST -> HOME move
 * expands to FIRST -> SECOND -> THIRD -> HOME; a loop traverses all four legs.
 */
export function forwardBaseLegs(
  fromBase: BaseId | string | null | undefined,
  toBase?: BaseId | string | null,
  loop = false,
): Array<[BaseId, BaseId]> {
  const from = normalizeBaseId(fromBase);
  const to = normalizeBaseId(toBase ?? from);
  const fromIdx = FORWARD_BASE_ORDER.indexOf(from);
  const toIdx = FORWARD_BASE_ORDER.indexOf(to);
  if (loop) {
    return [0, 1, 2, 3].map((offset) => {
      const a = FORWARD_BASE_ORDER[(fromIdx + offset) % 4];
      const b = FORWARD_BASE_ORDER[(fromIdx + offset + 1) % 4];
      return [a, b];
    });
  }
  if (fromIdx === toIdx) return [];
  const legs: Array<[BaseId, BaseId]> = [];
  let cursor = fromIdx;
  let guard = 0;
  while (cursor !== toIdx && guard < 4) {
    const next = (cursor + 1) % 4;
    legs.push([FORWARD_BASE_ORDER[cursor], FORWARD_BASE_ORDER[next]]);
    cursor = next;
    guard += 1;
  }
  return legs;
}

function appendCornerArc(
  out: Vec3Tuple[],
  prev: Vec3Tuple,
  corner: Vec3Tuple,
  next: Vec3Tuple,
  radius: number,
) {
  const incoming = horizontalUnit(prev, corner);
  const outgoing = horizontalUnit(corner, next);
  const inLen = horizontalDistance(prev, corner);
  const outLen = horizontalDistance(corner, next);
  const r = Math.max(0, Math.min(radius, inLen * 0.2, outLen * 0.2));
  if (r <= 1e-6) {
    out.push(corner);
    return;
  }
  const approach = subtract(corner, scale(incoming, r));
  const exit = add(corner, scale(outgoing, r));
  // A quadratic Bezier whose control point is the bag center rounds the
  // corner while keeping the adjacent straight legs on the base path.
  const steps = 4;
  for (let i = 0; i <= steps; i += 1) {
    const t = i / steps;
    const oneMinus = 1 - t;
    const p: Vec3Tuple = [
      oneMinus * oneMinus * approach[0] + 2 * oneMinus * t * corner[0] + t * t * exit[0],
      oneMinus * oneMinus * approach[1] + 2 * oneMinus * t * corner[1] + t * t * exit[1],
      oneMinus * oneMinus * approach[2] + 2 * oneMinus * t * corner[2] + t * t * exit[2],
    ];
    if (out.length === 0 || horizontalDistance(out[out.length - 1], p) > 1e-6) {
      out.push(p);
    }
  }
}

function buildCumulativeLengths(points: Vec3Tuple[]): number[] {
  const cumulative = [0];
  for (let i = 1; i < points.length; i += 1) {
    cumulative.push(cumulative[i - 1] + horizontalDistance(points[i - 1], points[i]));
  }
  return cumulative;
}

export function samplePathPoints(
  points: Vec3Tuple[],
  cumulativeLengths: number[],
  distance: number,
): RunnerPathSample {
  if (points.length === 0) {
    return {
      position: HOME_GROUND_POINT,
      headingRad: 0,
      distance: 0,
      progress: 0,
      totalDistance: 0,
      atEnd: true,
    };
  }
  const total = cumulativeLengths[cumulativeLengths.length - 1] ?? 0;
  if (points.length === 1 || total <= 1e-9) {
    return {
      position: points[0],
      headingRad: 0,
      distance: 0,
      progress: 1,
      totalDistance: 0,
      atEnd: true,
    };
  }
  const clamped = Math.max(0, Math.min(total, distance));
  let segment = 1;
  while (segment < cumulativeLengths.length - 1 && cumulativeLengths[segment] < clamped) {
    segment += 1;
  }
  const startDist = cumulativeLengths[segment - 1];
  const endDist = cumulativeLengths[segment];
  const span = Math.max(1e-9, endDist - startDist);
  const localT = Math.max(0, Math.min(1, (clamped - startDist) / span));
  const a = points[segment - 1];
  const b = points[segment];
  const position = lerp(a, b, localT);
  const dx = b[0] - a[0];
  const dz = b[2] - a[2];
  // Three.js rotation.y rotates local +Z toward +X, so atan2(dx, dz) aligns
  // a runner's forward axis with the sampled segment tangent.
  const headingRad = Math.atan2(dx, dz);
  return {
    position,
    headingRad,
    distance: clamped,
    progress: total <= 0 ? 1 : clamped / total,
    totalDistance: total,
    atEnd: clamped >= total - 1e-6,
  };
}

export function buildRunnerPath(options: BuildRunnerPathOptions): RunnerPath {
  const fromBase = normalizeBaseId(options.fromBase);
  const loop = Boolean(options.loop);
  const toBase = loop ? fromBase : normalizeBaseId(options.toBase ?? fromBase);
  const legs = forwardBaseLegs(fromBase, toBase, loop);
  const startAnchor = options.startPoint ?? BASE_ANCHOR_POSITIONS[fromBase];
  const radius = options.roundingRadius ?? DEFAULT_BAG_ROUNDING_RADIUS_FT;

  let rawPoints: Vec3Tuple[];
  if (legs.length === 0) {
    rawPoints = [startAnchor];
  } else {
    rawPoints = [startAnchor];
    let cursor = 1;
    while (cursor < legs.length) {
      rawPoints.push(BASE_ANCHOR_POSITIONS[legs[cursor][0]]);
      cursor += 1;
    }
    rawPoints.push(BASE_ANCHOR_POSITIONS[legs[legs.length - 1][1]]);
  }

  let points: Vec3Tuple[];
  if (rawPoints.length <= 2 || radius <= 0) {
    points = rawPoints;
  } else {
    points = [rawPoints[0]];
    for (let i = 1; i < rawPoints.length - 1; i += 1) {
      appendCornerArc(points, rawPoints[i - 1], rawPoints[i], rawPoints[i + 1], radius);
      void horizontalDistance;
      void horizontalUnit;
    }
    points.push(rawPoints[rawPoints.length - 1]);
  }

  // Remove duplicate consecutive points while preserving order.
  const deduped: Vec3Tuple[] = [];
  for (const point of points) {
    if (deduped.length === 0 || horizontalDistance(deduped[deduped.length - 1], point) > 1e-6) {
      deduped.push(point);
    }
  }
  if (deduped.length === 0) deduped.push(startAnchor);

  const cumulativeLengths = buildCumulativeLengths(deduped);
  const totalLength = cumulativeLengths[cumulativeLengths.length - 1] ?? 0;

  return {
    fromBase,
    toBase,
    loop,
    points: deduped,
    cumulativeLengths,
    totalLength,
    sampleAt(progress: number) {
      const clampedT = Math.max(0, Math.min(1, Number.isFinite(progress) ? progress : 0));
      return samplePathPoints(deduped, cumulativeLengths, clampedT * totalLength);
    },
    sampleAtDistance(distance: number) {
      return samplePathPoints(deduped, cumulativeLengths, distance);
    },
  };
}

export function getRunnerIdlePosition(
  base: BaseId | string | null | undefined,
  offset = RUNNER_STOP_OFFSET,
): Vec3Tuple {
  const baseId = normalizeBaseId(base);
  const anchor = BASE_ANCHOR_POSITIONS[baseId];
  const idx = FORWARD_BASE_ORDER.indexOf(baseId);
  const previousBase = FORWARD_BASE_ORDER[(idx + FORWARD_BASE_ORDER.length - 1) % FORWARD_BASE_ORDER.length];
  const dir = horizontalUnit(BASE_ANCHOR_POSITIONS[previousBase], anchor);
  return add(anchor, scale(dir, -Math.max(0, offset)));
}

export function pathUtilsForTests() {
  return {
    horizontalDistance,
    horizontalUnit,
    subtract,
    add,
    scale,
    lerp,
    HOME_PLATE_CIRCLE_Y: HOME_PLATE_CIRCLE_POS[1],
  };
}
