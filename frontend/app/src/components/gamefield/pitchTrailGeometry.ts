import { pitchPointAt, type PitchPath, type PitchPathPoint } from './pitchPath';
import type { PitchTrailLinePattern } from './pitchTrailProfile';

export interface PitchTrailGeometryStyle {
  widthFt: number;
  linePattern: PitchTrailLinePattern;
  dashOnFt: number;
  dashOffFt: number;
}

export interface TaperedTrailGeometryData {
  positions: Float32Array;
  indices: Uint16Array | Uint32Array;
  radialSegments: number;
  ringCount: number;
}

export interface ReferenceLineOptions {
  sampleCount?: number;
  dashed?: boolean;
  dashOnFt?: number;
  dashOffFt?: number;
}

export interface ReferenceLineData {
  positions: Float32Array;
  sampleCount: number;
  segmentCount: number;
}

export interface TunnelSeparation {
  x: number;
  y: number;
  z: number;
}

export const SHADOW_BASE_SCALE = 1.15;
export const SHADOW_HEIGHT_SCALE = 0.08;
export const SHADOW_MIN_SCALE = 0.4;

const TAPER_START_U = 0.55;
const TAPER_MIN_FACTOR = 0.45;

interface ArcSample {
  point: PitchPathPoint;
  distance: number;
  u: number;
}

interface ArcPath {
  samples: ArcSample[];
  total: number;
}

function clamp01(value: number): number {
  return Math.max(0, Math.min(1, value));
}

function interpolatePoint(
  a: PitchPathPoint,
  b: PitchPathPoint,
  t: number,
): PitchPathPoint {
  return {
    x: a.x + (b.x - a.x) * t,
    y: a.y + (b.y - a.y) * t,
    z: a.z + (b.z - a.z) * t,
  };
}

function buildArcPath(samples: PitchPathPoint[]): ArcPath {
  const arcSamples: ArcSample[] = [];
  let total = 0;
  const lastIndex = Math.max(1, samples.length - 1);
  for (let index = 0; index < samples.length; index += 1) {
    if (index > 0) {
      const previous = samples[index - 1];
      const current = samples[index];
      total += Math.hypot(
        current.x - previous.x,
        current.y - previous.y,
        current.z - previous.z,
      );
    }
    arcSamples.push({
      point: samples[index],
      distance: total,
      u: index / lastIndex,
    });
  }
  return { samples: arcSamples, total };
}

function sampleArcAt(arc: ArcPath, distance: number): { point: PitchPathPoint; u: number } {
  const first = arc.samples[0];
  if (!first) return { point: { x: 0, y: 0, z: 0 }, u: 0 };
  if (arc.samples.length === 1 || distance <= 0) {
    return { point: first.point, u: first.u };
  }
  const last = arc.samples[arc.samples.length - 1];
  if (distance >= last.distance) return { point: last.point, u: last.u };

  for (let index = 1; index < arc.samples.length; index += 1) {
    const previous = arc.samples[index - 1];
    const current = arc.samples[index];
    if (distance <= current.distance) {
      const span = current.distance - previous.distance;
      const t = span > 1e-9 ? (distance - previous.distance) / span : 0;
      return {
        point: interpolatePoint(previous.point, current.point, t),
        u: previous.u + (current.u - previous.u) * t,
      };
    }
  }
  return { point: last.point, u: last.u };
}

function arcRanges(
  arc: ArcPath,
  linePattern: PitchTrailLinePattern,
  dashOnFt: number,
  dashOffFt: number,
): Array<[number, number]> {
  if (arc.total <= 1e-9) return [];
  if (linePattern === 'solid') return [[0, arc.total]];
  const onFt = Math.max(0.05, dashOnFt);
  const offFt = Math.max(0.05, dashOffFt);
  const ranges: Array<[number, number]> = [];
  let distance = 0;
  while (distance < arc.total) {
    const end = Math.min(arc.total, distance + onFt);
    if (end > distance) ranges.push([distance, end]);
    distance = end + offFt;
  }
  return ranges;
}

function normalizeVector(vector: PitchPathPoint): PitchPathPoint {
  const length = Math.hypot(vector.x, vector.y, vector.z);
  if (length <= 1e-9) return { x: 0, y: 0, z: 1 };
  return { x: vector.x / length, y: vector.y / length, z: vector.z / length };
}

function cross(
  a: PitchPathPoint,
  b: PitchPathPoint,
): PitchPathPoint {
  return {
    x: a.y * b.z - a.z * b.y,
    y: a.z * b.x - a.x * b.z,
    z: a.x * b.y - a.y * b.x,
  };
}

function tangentAt(points: PitchPathPoint[], index: number): PitchPathPoint {
  const current = points[index];
  const previous = points[Math.max(0, index - 1)];
  const next = points[Math.min(points.length - 1, index + 1)];
  return normalizeVector({
    x: next.x - previous.x,
    y: next.y - previous.y,
    z: next.z - previous.z,
  });
}

function ringBasis(tangent: PitchPathPoint): {
  side: PitchPathPoint;
  up: PitchPathPoint;
} {
  const reference =
    Math.abs(tangent.y) > 0.92
      ? { x: 1, y: 0, z: 0 }
      : { x: 0, y: 1, z: 0 };
  const side = normalizeVector(cross(tangent, reference));
  const up = normalizeVector(cross(side, tangent));
  return { side, up };
}

export function buildZeroBreakPath(path: PitchPath): PitchPath {
  return {
    release: path.release,
    plate: [
      path.plate[0] - path.pfx[0],
      path.plate[1] - path.pfx[1],
      path.plate[2],
    ],
    pfx: [0, 0],
    flightTime: path.flightTime,
    breakPower: path.breakPower,
  };
}

export function samplePitchPath(path: PitchPath, sampleCount: number): PitchPathPoint[] {
  const count = Math.max(2, Math.floor(sampleCount));
  const duration = Math.max(path.flightTime, 0.01);
  const samples: PitchPathPoint[] = [];
  for (let index = 0; index < count; index += 1) {
    const time = (duration * index) / (count - 1);
    samples.push(pitchPointAt(time, path));
  }
  return samples;
}

export function taperFactorAt(u: number): number {
  const progress = clamp01(u);
  const t = clamp01((progress - TAPER_START_U) / (1 - TAPER_START_U));
  const smooth = t * t * (3 - 2 * t);
  return TAPER_MIN_FACTOR + (1 - TAPER_MIN_FACTOR) * smooth;
}

export function buildTaperedTrailGeometryData(
  samples: PitchPathPoint[],
  style: PitchTrailGeometryStyle,
  radialSegments = 6,
): TaperedTrailGeometryData {
  const radiusSegments = Math.max(3, Math.floor(radialSegments));
  if (samples.length < 2) {
    return {
      positions: new Float32Array(0),
      indices: new Uint16Array(0),
      radialSegments: radiusSegments,
      ringCount: 0,
    };
  }

  const arc = buildArcPath(samples);
  const ranges = arcRanges(arc, style.linePattern, style.dashOnFt, style.dashOffFt);
  const positions: number[] = [];
  const indices: number[] = [];
  const maxRadius = Math.max(0.02, style.widthFt * 0.5);
  let ringCount = 0;

  for (const [startDistance, endDistance] of ranges) {
    const segmentRings: Array<{ point: PitchPathPoint; u: number }> = [];
    if (
      style.linePattern === 'solid' &&
      startDistance <= 1e-9 &&
      endDistance >= arc.total - 1e-9
    ) {
      for (const sample of arc.samples) {
        segmentRings.push({ point: sample.point, u: sample.u });
      }
    } else {
      const span = Math.max(0, endDistance - startDistance);
      const segments = Math.max(2, Math.ceil(span / 1.5) + 1);
      for (let index = 0; index < segments; index += 1) {
        const distance = startDistance + (span * index) / (segments - 1);
        const sampled = sampleArcAt(arc, distance);
        segmentRings.push(sampled);
      }
    }
    if (segmentRings.length < 2) continue;

    const points = segmentRings.map((ring) => ring.point);
    const baseVertex = positions.length / 3;

    for (let ringIndex = 0; ringIndex < segmentRings.length; ringIndex += 1) {
      const ring = segmentRings[ringIndex];
      const tangent = tangentAt(points, ringIndex);
      const { side, up } = ringBasis(tangent);
      const radius = maxRadius * taperFactorAt(ring.u);
      for (let radial = 0; radial < radiusSegments; radial += 1) {
        const angle = (Math.PI * 2 * radial) / radiusSegments;
        const cos = Math.cos(angle);
        const sin = Math.sin(angle);
        positions.push(
          ring.point.x + side.x * cos * radius + up.x * sin * radius,
          ring.point.y + side.y * cos * radius + up.y * sin * radius,
          ring.point.z + side.z * cos * radius + up.z * sin * radius,
        );
      }
      ringCount += 1;
    }

    for (let ringIndex = 0; ringIndex < segmentRings.length - 1; ringIndex += 1) {
      for (let radial = 0; radial < radiusSegments; radial += 1) {
        const a = baseVertex + (ringIndex * radiusSegments) + radial;
        const b = baseVertex + (ringIndex * radiusSegments) + ((radial + 1) % radiusSegments);
        const c = a + radiusSegments;
        const d = b + radiusSegments;
        indices.push(a, c, b, b, c, d);
      }
    }
  }

  const vertexCount = positions.length / 3;
  const finalIndices =
    vertexCount > 65535
      ? new Uint32Array(indices)
      : new Uint16Array(indices);
  return {
    positions: new Float32Array(positions),
    indices: finalIndices,
    radialSegments: radiusSegments,
    ringCount,
  };
}

export function buildReferenceLineData(
  path: PitchPath,
  options: ReferenceLineOptions = {},
): ReferenceLineData {
  const sampleCount = Math.max(2, Math.floor(options.sampleCount ?? 32));
  const samples = samplePitchPath(path, sampleCount);
  const positions: number[] = [];

  if (!options.dashed) {
    for (let index = 0; index < samples.length - 1; index += 1) {
      const start = samples[index];
      const end = samples[index + 1];
      positions.push(start.x, start.y, start.z, end.x, end.y, end.z);
    }
  } else {
    const arc = buildArcPath(samples);
    const ranges = arcRanges(
      arc,
      'dashed',
      options.dashOnFt ?? 1.4,
      options.dashOffFt ?? 0.7,
    );
    for (const [startDistance, endDistance] of ranges) {
      const start = sampleArcAt(arc, startDistance).point;
      const end = sampleArcAt(arc, endDistance).point;
      positions.push(start.x, start.y, start.z, end.x, end.y, end.z);
    }
  }

  return {
    positions: new Float32Array(positions),
    sampleCount,
    segmentCount: positions.length / 6,
  };
}

export function resolveTunnelSeparation(
  pathA: PitchPath,
  pathB: PitchPath,
  u: number,
): TunnelSeparation {
  const progress = clamp01(u);
  const a = pitchPointAt(Math.max(pathA.flightTime, 0.01) * progress, pathA);
  const b = pitchPointAt(Math.max(pathB.flightTime, 0.01) * progress, pathB);
  return {
    x: a.x - b.x,
    y: a.y - b.y,
    z: a.z - b.z,
  };
}

export function resolveShadowScale(ballHeight: number): number {
  const height = Number.isFinite(ballHeight) ? ballHeight : 0;
  return Math.max(SHADOW_MIN_SCALE, SHADOW_BASE_SCALE - height * SHADOW_HEIGHT_SCALE);
}
