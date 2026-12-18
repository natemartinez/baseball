import type { PitchArsenalItem } from '../../types/api';
import {
  computeBaselineEffectiveness,
  applyEffectivenessToBreak,
} from '../../services/effectivenessModel';
import {
  movementForPitch,
  resolveHorizontalBreakInches,
  type PitcherHand,
} from '../../services/pitchTrajectory';
import { pitchPointAt, type PitchPath, type PitchPathPoint } from './pitchPath';

export type PitchTrailFamily =
  | 'FOUR_SEAM'
  | 'SINKER'
  | 'CUTTER'
  | 'SLIDER'
  | 'SWEEPER'
  | 'CURVE'
  | 'CHANGEUP'
  | 'SPLITTER'
  | 'OTHER';

export type PitchTrailLinePattern = 'solid' | 'dashed' | 'dotted' | 'segmented';

export interface PitchTrailPreviewInput {
  pitch: PitchArsenalItem;
  pitcherHand: PitcherHand;
  /** Scene-space release point: [x, height, -depth]. */
  release: [number, number, number];
  /** Statcast-style plate target in scene units: x and height (z). */
  target: { x: number; z: number };
  effectiveness?: number;
}

export interface PitchTrailStyle {
  family: PitchTrailFamily;
  primaryColor: string;
  accentColor: string;
  opacity: number;
  widthFt: number;
  linePattern: PitchTrailLinePattern;
  dashOnFt: number;
  dashOffFt: number;
  markerSpacingFt: number;
  markerSizeFt: number;
  flowSpeed: number;
  endEmphasis: boolean;
  tunnelGuide: boolean;
}

export interface PitchTrailProfile {
  family: PitchTrailFamily;
  path: PitchPath;
  samples: PitchPathPoint[];
  referenceLine: [PitchPathPoint, PitchPathPoint];
  effectiveHorizontalBreakIn: number;
  effectiveVerticalBreakIn: number;
  velocityMph: number;
  flightTimeS: number;
  spinAxisDeg: number;
  style: PitchTrailStyle;
}

const BASE_STYLES: Record<PitchTrailFamily, PitchTrailStyle> = {
  FOUR_SEAM: {
    family: 'FOUR_SEAM',
    primaryColor: '#67E8F9',
    accentColor: '#E0F2FE',
    opacity: 0.78,
    widthFt: 0.13,
    linePattern: 'solid',
    dashOnFt: 1.5,
    dashOffFt: 0.5,
    markerSpacingFt: 2.2,
    markerSizeFt: 0.065,
    flowSpeed: 1.25,
    endEmphasis: false,
    tunnelGuide: true,
  },
  SINKER: {
    family: 'SINKER',
    primaryColor: '#2DD4BF',
    accentColor: '#99F6E4',
    opacity: 0.82,
    widthFt: 0.18,
    linePattern: 'solid',
    dashOnFt: 1.5,
    dashOffFt: 0.5,
    markerSpacingFt: 2.4,
    markerSizeFt: 0.07,
    flowSpeed: 1.1,
    endEmphasis: true,
    tunnelGuide: true,
  },
  CUTTER: {
    family: 'CUTTER',
    primaryColor: '#FBBF24',
    accentColor: '#FDE68A',
    opacity: 0.82,
    widthFt: 0.13,
    linePattern: 'solid',
    dashOnFt: 1.2,
    dashOffFt: 0.45,
    markerSpacingFt: 1.9,
    markerSizeFt: 0.06,
    flowSpeed: 1.15,
    endEmphasis: true,
    tunnelGuide: true,
  },
  SLIDER: {
    family: 'SLIDER',
    primaryColor: '#C084FC',
    accentColor: '#E9D5FF',
    opacity: 0.8,
    widthFt: 0.17,
    linePattern: 'segmented',
    dashOnFt: 1.8,
    dashOffFt: 0.55,
    markerSpacingFt: 2.0,
    markerSizeFt: 0.07,
    flowSpeed: 1.0,
    endEmphasis: true,
    tunnelGuide: true,
  },
  SWEEPER: {
    family: 'SWEEPER',
    primaryColor: '#E879F9',
    accentColor: '#F5D0FE',
    opacity: 0.84,
    widthFt: 0.2,
    linePattern: 'segmented',
    dashOnFt: 2.2,
    dashOffFt: 0.65,
    markerSpacingFt: 2.5,
    markerSizeFt: 0.075,
    flowSpeed: 0.95,
    endEmphasis: true,
    tunnelGuide: true,
  },
  CURVE: {
    family: 'CURVE',
    primaryColor: '#60A5FA',
    accentColor: '#BFDBFE',
    opacity: 0.82,
    widthFt: 0.19,
    linePattern: 'dotted',
    dashOnFt: 0.3,
    dashOffFt: 0.5,
    markerSpacingFt: 1.4,
    markerSizeFt: 0.08,
    flowSpeed: 0.85,
    endEmphasis: true,
    tunnelGuide: true,
  },
  CHANGEUP: {
    family: 'CHANGEUP',
    primaryColor: '#FDBA74',
    accentColor: '#FED7AA',
    opacity: 0.58,
    widthFt: 0.16,
    linePattern: 'dashed',
    dashOnFt: 1.15,
    dashOffFt: 0.65,
    markerSpacingFt: 2.7,
    markerSizeFt: 0.06,
    flowSpeed: 0.85,
    endEmphasis: false,
    tunnelGuide: false,
  },
  SPLITTER: {
    family: 'SPLITTER',
    primaryColor: '#93C5FD',
    accentColor: '#E0F2FE',
    opacity: 0.8,
    widthFt: 0.14,
    linePattern: 'dashed',
    dashOnFt: 1.0,
    dashOffFt: 0.45,
    markerSpacingFt: 1.25,
    markerSizeFt: 0.075,
    flowSpeed: 1.15,
    endEmphasis: true,
    tunnelGuide: true,
  },
  OTHER: {
    family: 'OTHER',
    primaryColor: '#E2E8F0',
    accentColor: '#FFFFFF',
    opacity: 0.7,
    widthFt: 0.15,
    linePattern: 'solid',
    dashOnFt: 1.5,
    dashOffFt: 0.5,
    markerSpacingFt: 2.2,
    markerSizeFt: 0.065,
    flowSpeed: 1.0,
    endEmphasis: false,
    tunnelGuide: true,
  },
};

function clamp(value: number, low: number, high: number): number {
  return Math.max(low, Math.min(high, value));
}

export function classifyPitchFamily(
  pitch: PitchArsenalItem,
  effectiveHbIn: number,
  effectiveIvbIn: number,
): PitchTrailFamily {
  const name = String(pitch.name ?? '').toLowerCase();
  const category = String(pitch.category ?? '').toLowerCase();

  if (name.includes('sweep')) return 'SWEEPER';
  if (name.includes('slider') || name.includes('slurve') || name.includes('gyro')) return 'SLIDER';
  if (name.includes('curve') || name.includes('hook') || name.includes('bend')) return 'CURVE';
  if (name.includes('split') || name.includes('fork')) return 'SPLITTER';
  if (name.includes('change') || name.includes('circle') || name.includes('palm')) return 'CHANGEUP';
  if (name.includes('cutter') || name.includes('cut fastball')) return 'CUTTER';
  if (
    name.includes('sinker') ||
    name.includes('two-seam') ||
    name.includes('2-seam') ||
    name.includes('twoseam') ||
    name.includes('2seam')
  ) {
    return 'SINKER';
  }
  if (
    name.includes('four-seam') ||
    name.includes('4-seam') ||
    name.includes('fourseam') ||
    name.includes('4seam') ||
    name.includes('fastball')
  ) {
    return 'FOUR_SEAM';
  }

  if (category.includes('breaking')) {
    if (Math.abs(effectiveHbIn) >= 13) return 'SWEEPER';
    if (effectiveIvbIn <= 4 && Math.abs(effectiveHbIn) < 8) return 'CURVE';
    return 'SLIDER';
  }
  if (category.includes('offspeed') || category.includes('change')) {
    return effectiveIvbIn <= 4 ? 'SPLITTER' : 'CHANGEUP';
  }
  if (effectiveIvbIn >= 12 && effectiveHbIn > -10) return 'FOUR_SEAM';
  if (Math.abs(effectiveHbIn) >= 10) return 'SINKER';
  return 'OTHER';
}

export function buildPitchTrailProfile(input: PitchTrailPreviewInput): PitchTrailProfile {
  const { pitch, pitcherHand, release, target } = input;
  const velocityMph =
    Number.isFinite(pitch.velocity_mph) && pitch.velocity_mph > 0
      ? pitch.velocity_mph
      : 93;
  const fallbackMovement = movementForPitch(pitch.name);
  const rawHb = pitch.horizontal_break_in ?? fallbackMovement.hb;
  const rawIvb = pitch.induced_vertical_break_in ?? fallbackMovement.ivb;
  const effectiveness =
    input.effectiveness ??
    computeBaselineEffectiveness(
      velocityMph,
      pitch.break_rating ?? 75,
      pitch.spin_rpm ?? 2400,
      pitch.control_rating ?? 75,
    );
  const [effectiveHbIn, effectiveIvbIn] = applyEffectivenessToBreak(
    rawHb,
    rawIvb,
    effectiveness,
  );
  const sceneHbIn = resolveHorizontalBreakInches(effectiveHbIn, pitcherHand);
  const flightTimeS = Math.max(0.05, 59.5 / (velocityMph * 1.4667));
  const path: PitchPath = {
    release,
    plate: [target.x, target.z, 0],
    pfx: [sceneHbIn / 12, effectiveIvbIn / 12],
    flightTime: flightTimeS,
  };
  const family = classifyPitchFamily(pitch, effectiveHbIn, effectiveIvbIn);
  const baseStyle = BASE_STYLES[family];
  const breakMagnitude = Math.hypot(effectiveHbIn, effectiveIvbIn);
  const breakScale = clamp(breakMagnitude / 26, 0, 1);
  const spinRpm = pitch.spin_rpm ?? 2400;
  const spinScale = clamp((spinRpm - 1800) / 1600, 0, 1);
  const velocityScale = clamp(velocityMph / 92, 0.8, 1.25);
  const style: PitchTrailStyle = {
    ...baseStyle,
    opacity: clamp(baseStyle.opacity + breakScale * 0.08, 0.4, 0.95),
    widthFt: Number((baseStyle.widthFt + breakScale * 0.055).toFixed(3)),
    markerSpacingFt: Number(
      (baseStyle.markerSpacingFt * (1 - spinScale * 0.22)).toFixed(3),
    ),
    flowSpeed: Number((baseStyle.flowSpeed * velocityScale).toFixed(3)),
  };

  const samples: PitchPathPoint[] = [];
  const sampleCount = 40;
  for (let index = 0; index < sampleCount; index += 1) {
    const t = (flightTimeS * index) / (sampleCount - 1);
    samples.push(pitchPointAt(t, path));
  }
  const releasePoint = samples[0];
  const platePoint = samples[samples.length - 1];

  return {
    family,
    path,
    samples,
    referenceLine: [releasePoint, platePoint],
    effectiveHorizontalBreakIn: effectiveHbIn,
    effectiveVerticalBreakIn: effectiveIvbIn,
    velocityMph,
    flightTimeS,
    spinAxisDeg: pitch.spin_axis_deg ?? 180,
    style,
  };
}

interface ArcPoint {
  point: PitchPathPoint;
  distance: number;
}

function cumulativeArcPoints(samples: PitchPathPoint[]): { points: ArcPoint[]; total: number } {
  const points: ArcPoint[] = [];
  let total = 0;
  for (let index = 0; index < samples.length; index += 1) {
    if (index > 0) {
      const prev = samples[index - 1];
      const current = samples[index];
      total += Math.hypot(current.x - prev.x, current.y - prev.y, current.z - prev.z);
    }
    points.push({ point: samples[index], distance: total });
  }
  return { points, total };
}

function pointAtArcDistance(points: ArcPoint[], distance: number): PitchPathPoint {
  if (distance <= 0 || points.length === 0) {
    return points[0]?.point ?? { x: 0, y: 0, z: 0 };
  }
  const last = points[points.length - 1];
  if (distance >= last.distance) return last.point;
  for (let index = 1; index < points.length; index += 1) {
    const prev = points[index - 1];
    const current = points[index];
    if (distance <= current.distance) {
      const span = current.distance - prev.distance;
      const t = span > 1e-9 ? (distance - prev.distance) / span : 0;
      return {
        x: prev.point.x + (current.point.x - prev.point.x) * t,
        y: prev.point.y + (current.point.y - prev.point.y) * t,
        z: prev.point.z + (current.point.z - prev.point.z) * t,
      };
    }
  }
  return last.point;
}

/** Samples marker/bead positions along the path at fixed arc-length intervals. */
export function samplePitchTrailMarkers(
  samples: PitchPathPoint[],
  spacingFt: number,
): PitchPathPoint[] {
  if (samples.length < 2) return [];
  const { points, total } = cumulativeArcPoints(samples);
  const spacing = Math.max(0.15, spacingFt);
  const markers: PitchPathPoint[] = [];
  for (let distance = spacing * 0.6; distance < total; distance += spacing) {
    markers.push(pointAtArcDistance(points, distance));
  }
  return markers;
}

/** Builds dashed/segmented line segment pairs along the path by arc length. */
export function buildPitchTrailSegments(
  samples: PitchPathPoint[],
  dashOnFt: number,
  dashOffFt: number,
): Array<[PitchPathPoint, PitchPathPoint]> {
  if (samples.length < 2) return [];
  const { points, total } = cumulativeArcPoints(samples);
  const onFt = Math.max(0.05, dashOnFt);
  const offFt = Math.max(0.05, dashOffFt);
  const segments: Array<[PitchPathPoint, PitchPathPoint]> = [];
  let distance = 0;
  while (distance < total) {
    const end = Math.min(total, distance + onFt);
    if (end > distance) {
      segments.push([
        pointAtArcDistance(points, distance),
        pointAtArcDistance(points, end),
      ]);
    }
    distance = end + offFt;
  }
  return segments;
}
