import type { BattedBallSample, TrajectoryEvent } from '../../types/api';

const DISCONTINUITY_EVENT_TYPES = new Set<string>([
  'TOUCHDOWN',
  'BOUNCE',
  'WALL_HIT',
  'DEFLECT',
]);

export interface TrajectoryIndexResult {
  index: number;
  nextIndex: number;
  alpha: number;
  clampedElapsed: number;
  timestamps: number[];
}

export interface SampledTrajectoryPoint {
  pos: [number, number, number];
  vel: [number, number, number];
  index: number;
  nextIndex: number;
  alpha: number;
}

function finiteOr(value: unknown, fallback: number): number {
  return typeof value === 'number' && Number.isFinite(value) ? value : fallback;
}

function toVec3(sample: BattedBallSample): [number, number, number] {
  return [finiteOr(sample[0], 0), finiteOr(sample[1], 0), finiteOr(sample[2], 0)];
}

export function resolveTrajectoryTimestamps(
  samples: readonly BattedBallSample[],
  hangTime: number,
): number[] {
  const n = samples.length;
  if (n === 0) return [];
  if (n === 1) return [finiteOr(samples[0][3], 0)];

  const duration = Math.max(0.05, finiteOr(hangTime, 0.05));
  const hasEndpointTimestamps =
    typeof samples[0][3] === 'number' &&
    Number.isFinite(samples[0][3]) &&
    typeof samples[n - 1][3] === 'number' &&
    Number.isFinite(samples[n - 1][3]);

  const out: number[] = new Array(n);
  if (hasEndpointTimestamps) {
    let prev = samples[0][3] as number;
    out[0] = prev;
    for (let i = 1; i < n; i++) {
      const raw = samples[i][3];
      const fallback = prev + (duration - prev) / Math.max(1, n - i);
      const t = typeof raw === 'number' && Number.isFinite(raw) ? raw : fallback;
      out[i] = Math.max(prev, t);
      prev = out[i];
    }
    return out;
  }

  for (let i = 0; i < n; i++) {
    out[i] = (i / (n - 1)) * duration;
  }
  return out;
}

export function resolveTrajectoryIndexAlpha(
  samples: readonly BattedBallSample[],
  elapsed: number,
  hangTime: number,
): TrajectoryIndexResult {
  const n = samples.length;
  if (n === 0) {
    return { index: 0, nextIndex: 0, alpha: 0, clampedElapsed: 0, timestamps: [] };
  }
  const lastIndex = n - 1;
  const timestamps = resolveTrajectoryTimestamps(samples, hangTime);
  if (lastIndex === 0) {
    return { index: 0, nextIndex: 0, alpha: 0, clampedElapsed: timestamps[0], timestamps };
  }

  const duration = Math.max(0.05, finiteOr(hangTime, 0.05));
  const endTime = Math.max(duration, timestamps[lastIndex]);
  const safeElapsed = Math.max(0.0, finiteOr(elapsed, 0));

  if (safeElapsed >= duration && safeElapsed >= timestamps[lastIndex]) {
    return {
      index: lastIndex,
      nextIndex: lastIndex,
      alpha: 1.0,
      clampedElapsed: endTime,
      timestamps,
    };
  }

  const hasEndpointTimestamps =
    typeof samples[0][3] === 'number' &&
    Number.isFinite(samples[0][3]) &&
    typeof samples[lastIndex][3] === 'number' &&
    Number.isFinite(samples[lastIndex][3]);

  if (hasEndpointTimestamps) {
    let i = 0;
    while (i < lastIndex - 1 && timestamps[i + 1] <= safeElapsed) {
      i++;
    }
    const t0 = timestamps[i];
    const t1 = timestamps[i + 1];
    const dt = Math.max(1e-4, t1 - t0);
    const alpha = Math.min(1.0, Math.max(0.0, (safeElapsed - t0) / dt));
    return { index: i, nextIndex: i + 1, alpha, clampedElapsed: safeElapsed, timestamps };
  }

  const progress = Math.min(1.0, safeElapsed / duration);
  const scaled = progress * lastIndex;
  const index = Math.min(Math.floor(scaled), lastIndex);
  const nextIndex = Math.min(index + 1, lastIndex);
  const alpha = scaled - index;
  return { index, nextIndex, alpha, clampedElapsed: safeElapsed, timestamps };
}

function findDiscontinuityIndices(
  samples: readonly BattedBallSample[],
  timestamps: readonly number[],
  events?: readonly TrajectoryEvent[] | null,
): Set<number> {
  const breaks = new Set<number>();
  const n = samples.length;
  if (n < 3) return breaks;

  if (Array.isArray(events) && events.length > 0) {
    for (const evt of events) {
      if (!evt || !DISCONTINUITY_EVENT_TYPES.has(evt.type)) continue;
      if (typeof evt.t !== 'number' || !Number.isFinite(evt.t)) continue;
      let bestIdx = -1;
      let bestDist = Infinity;
      for (let i = 1; i < n - 1; i++) {
        const d = Math.abs(timestamps[i] - evt.t);
        if (d < bestDist) {
          bestDist = d;
          bestIdx = i;
        }
      }
      if (bestIdx > 0 && bestDist <= 0.035) {
        breaks.add(bestIdx);
      }
    }
    return breaks;
  }

  // Fallback discontinuity detection when raw samples lack explicit event metadata:
  // detect touchdowns, turf bounces, and strong horizontal direction reversals.
  for (let i = 1; i < n - 1; i++) {
    const zPrev = finiteOr(samples[i - 1][2], 0);
    const zCurr = finiteOr(samples[i][2], 0);
    const zNext = finiteOr(samples[i + 1][2], 0);
    if (zCurr <= 0.15 && zPrev > zCurr + 0.05 && (zNext > zCurr + 0.05 || zNext <= 0.15)) {
      breaks.add(i);
      continue;
    }
    const dx1 = finiteOr(samples[i][0], 0) - finiteOr(samples[i - 1][0], 0);
    const dy1 = finiteOr(samples[i][1], 0) - finiteOr(samples[i - 1][1], 0);
    const dx2 = finiteOr(samples[i + 1][0], 0) - finiteOr(samples[i][0], 0);
    const dy2 = finiteOr(samples[i + 1][1], 0) - finiteOr(samples[i][1], 0);
    if (dx1 * dx2 + dy1 * dy2 < -1e-3) {
      breaks.add(i);
    }
  }
  return breaks;
}

function besselSlopeAxis(
  k: number,
  segStart: number,
  segEnd: number,
  coords: readonly number[],
  timestamps: readonly number[],
): number {
  if (k > segStart && k < segEnd) {
    const dtPrev = Math.max(1e-5, timestamps[k] - timestamps[k - 1]);
    const dtNext = Math.max(1e-5, timestamps[k + 1] - timestamps[k]);
    const sPrev = (coords[k] - coords[k - 1]) / dtPrev;
    const sNext = (coords[k + 1] - coords[k]) / dtNext;
    return (dtNext * sPrev + dtPrev * sNext) / (dtPrev + dtNext);
  }
  if (k === segStart) {
    const dt0 = Math.max(1e-5, timestamps[k + 1] - timestamps[k]);
    const dt1 = Math.max(1e-5, timestamps[k + 2] - timestamps[k + 1]);
    const s0 = (coords[k + 1] - coords[k]) / dt0;
    const s1 = (coords[k + 2] - coords[k + 1]) / dt1;
    return ((2 * dt0 + dt1) * s0 - dt0 * s1) / (dt0 + dt1);
  }
  const dt0 = Math.max(1e-5, timestamps[k - 1] - timestamps[k - 2]);
  const dt1 = Math.max(1e-5, timestamps[k] - timestamps[k - 1]);
  const s0 = (coords[k - 1] - coords[k - 2]) / dt0;
  const s1 = (coords[k] - coords[k - 1]) / dt1;
  return ((2 * dt1 + dt0) * s1 - dt1 * s0) / (dt0 + dt1);
}

/**
 * Shared event-aware cubic Hermite spline sampler in Statcast field space (+x RF, +y CF, +z up).
 * Breaks tangent continuity at collision/deflection events so ground bounces and wall caroms remain sharp.
 */
export function sampleBattedBallTrajectory(
  samples: readonly BattedBallSample[] | null | undefined,
  elapsed: number,
  hangTime: number,
  events?: readonly TrajectoryEvent[] | null,
): SampledTrajectoryPoint {
  if (!samples || samples.length === 0) {
    return { pos: [0, 40, 1], vel: [0, 0, 0], index: 0, nextIndex: 0, alpha: 0 };
  }
  if (samples.length === 1) {
    return { pos: toVec3(samples[0]), vel: [0, 0, 0], index: 0, nextIndex: 0, alpha: 0 };
  }

  const { index, nextIndex, alpha, timestamps } = resolveTrajectoryIndexAlpha(
    samples,
    elapsed,
    hangTime,
  );
  const n = samples.length;
  if (index === nextIndex) {
    const pLast = toVec3(samples[n - 1]);
    const pPrev = toVec3(samples[Math.max(0, n - 2)]);
    const dtLast = Math.max(1e-4, timestamps[n - 1] - timestamps[Math.max(0, n - 2)]);
    return {
      pos: pLast,
      vel: [
        (pLast[0] - pPrev[0]) / dtLast,
        (pLast[1] - pPrev[1]) / dtLast,
        (pLast[2] - pPrev[2]) / dtLast,
      ],
      index,
      nextIndex,
      alpha,
    };
  }

  const dt = timestamps[nextIndex] - timestamps[index];
  const p0 = toVec3(samples[index]);
  const p1 = toVec3(samples[nextIndex]);

  const breaks = findDiscontinuityIndices(samples, timestamps, events);
  let segStart = 0;
  let segEnd = n - 1;
  for (const b of breaks) {
    if (b <= index && b > segStart) segStart = b;
    if (b >= nextIndex && b < segEnd) segEnd = b;
  }

  if (segEnd - segStart < 2 || dt <= 1e-5) {
    const invDt = dt > 1e-5 ? 1 / dt : 0;
    const pz = p0[2] + (p1[2] - p0[2]) * alpha;
    const clampedZ = Math.min(p0[2], p1[2]) >= 0 ? Math.max(0, pz) : pz;
    return {
      pos: [p0[0] + (p1[0] - p0[0]) * alpha, p0[1] + (p1[1] - p0[1]) * alpha, clampedZ],
      vel: [(p1[0] - p0[0]) * invDt, (p1[1] - p0[1]) * invDt, (p1[2] - p0[2]) * invDt],
      index,
      nextIndex,
      alpha,
    };
  }

  const xs = samples.map((s) => finiteOr(s[0], 0));
  const ys = samples.map((s) => finiteOr(s[1], 0));
  const zs = samples.map((s) => finiteOr(s[2], 0));

  const m0x = besselSlopeAxis(index, segStart, segEnd, xs, timestamps) * dt;
  const m1x = besselSlopeAxis(nextIndex, segStart, segEnd, xs, timestamps) * dt;
  const m0y = besselSlopeAxis(index, segStart, segEnd, ys, timestamps) * dt;
  const m1y = besselSlopeAxis(nextIndex, segStart, segEnd, ys, timestamps) * dt;
  const m0z = besselSlopeAxis(index, segStart, segEnd, zs, timestamps) * dt;
  const m1z = besselSlopeAxis(nextIndex, segStart, segEnd, zs, timestamps) * dt;

  const u = alpha;
  const u2 = u * u;
  const u3 = u2 * u;
  const h00 = 2 * u3 - 3 * u2 + 1;
  const h10 = u3 - 2 * u2 + u;
  const h01 = -2 * u3 + 3 * u2;
  const h11 = u3 - u2;

  const dh00 = (6 * u2 - 6 * u) / dt;
  const dh10 = (3 * u2 - 4 * u + 1) / dt;
  const dh01 = (-6 * u2 + 6 * u) / dt;
  const dh11 = (3 * u2 - 2 * u) / dt;

  const rawZ = h00 * p0[2] + h10 * m0z + h01 * p1[2] + h11 * m1z;
  const clampedZ = Math.min(p0[2], p1[2]) >= 0 ? Math.max(0, rawZ) : rawZ;

  return {
    pos: [
      h00 * p0[0] + h10 * m0x + h01 * p1[0] + h11 * m1x,
      h00 * p0[1] + h10 * m0y + h01 * p1[1] + h11 * m1y,
      clampedZ,
    ],
    vel: [
      dh00 * p0[0] + dh10 * m0x + dh01 * p1[0] + dh11 * m1x,
      dh00 * p0[1] + dh10 * m0y + dh01 * p1[1] + dh11 * m1y,
      dh00 * p0[2] + dh10 * m0z + dh01 * p1[2] + dh11 * m1z,
    ],
    index,
    nextIndex,
    alpha,
  };
}

/**
 * Generates dense Statcast curve vertices from backend samples using event-aware spline subdivision
 * so the rendered trace ribbon matches smooth air curvature and sharp bounce/wall corners.
 */
export function buildTrajectoryCurvePoints(
  samples: readonly BattedBallSample[] | null | undefined,
  hangTime: number,
  events?: readonly TrajectoryEvent[] | null,
  subdivisionsPerSpan: number = 3,
): [number, number, number][] {
  if (!samples || samples.length === 0) return [];
  if (samples.length === 1) return [toVec3(samples[0])];

  const subs = Math.max(1, Math.floor(subdivisionsPerSpan));
  const timestamps = resolveTrajectoryTimestamps(samples, hangTime);
  const pts: [number, number, number][] = [toVec3(samples[0])];

  for (let i = 0; i < samples.length - 1; i++) {
    const t0 = timestamps[i];
    const t1 = timestamps[i + 1];
    if (t1 - t0 > 1e-4 && subs > 1) {
      for (let s = 1; s < subs; s++) {
        const t = t0 + ((t1 - t0) * s) / subs;
        pts.push(sampleBattedBallTrajectory(samples, t, hangTime, events).pos);
      }
    }
    pts.push(toVec3(samples[i + 1]));
  }
  return pts;
}
