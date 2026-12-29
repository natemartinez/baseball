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
  | 'KNUCKLE_CURVE'
  | 'CHANGEUP'
  | 'SPLITTER'
  | 'OTHER';

export type PitchTrailLinePattern = 'solid' | 'dashed' | 'dotted' | 'segmented';

export interface PitchTrailLook {
  family: PitchTrailFamily;
  color: string;
  accentColor: string;
  width: number;
}

export interface PitchTrailLookInput {
  name: string;
  category?: string;
  velocityMph?: number;
  spinRpm?: number;
  horizontalBreakIn: number;
  verticalBreakIn: number;
}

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
  /** Color used for the stroboscopic mirage spheres in the pitch preview. */
  mirageColor: string;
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
    primaryColor: '#E2E8F0',
    accentColor: '#38BDF8',
    mirageColor: '#38BDF8',
    opacity: 0.84,
    widthFt: 0.14,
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
    mirageColor: '#2DD4BF',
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
    primaryColor: '#FDE047',
    accentColor: '#FEF9C3',
    mirageColor: '#FDE047',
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
    primaryColor: '#F59E0B',
    accentColor: '#FDE68A',
    mirageColor: '#F59E0B',
    opacity: 0.86,
    widthFt: 0.18,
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
    mirageColor: '#A855F7',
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
    mirageColor: '#60A5FA',
    opacity: 0.82,
    widthFt: 0.19,
    linePattern: 'solid',
    dashOnFt: 0.3,
    dashOffFt: 0.5,
    markerSpacingFt: 1.4,
    markerSizeFt: 0.08,
    flowSpeed: 0.85,
    endEmphasis: true,
    tunnelGuide: true,
  },
  KNUCKLE_CURVE: {
    family: 'KNUCKLE_CURVE',
    primaryColor: '#E62626',
    accentColor: '#FCA5A5',
    mirageColor: '#E62626',
    opacity: 0.88,
    widthFt: 0.2,
    linePattern: 'solid',
    dashOnFt: 1.5,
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
    mirageColor: '#FDBA74',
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
    mirageColor: '#93C5FD',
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
    primaryColor: '#CBD5E1',
    accentColor: '#F8FAFC',
    mirageColor: '#CBD5E1',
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

export function breakPowerForFamily(family: PitchTrailFamily): number {
  if (family === 'SWEEPER') return 3.0;
  if (
    family === 'SLIDER' ||
    family === 'CURVE' ||
    family === 'KNUCKLE_CURVE'
  ) {
    return 2.6;
  }
  return 2.0;
}

export interface PitchTrailIdentity {
  name?: string;
  category?: string;
}

export function classifyPitchFamilyByIdentity(
  pitch: PitchTrailIdentity,
  effectiveHbIn: number,
  effectiveIvbIn: number,
): PitchTrailFamily {
  const name = String(pitch.name ?? '').toLowerCase();
  const category = String(pitch.category ?? '').toLowerCase();

  if (name.includes('knuckle')) return 'KNUCKLE_CURVE';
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

export function classifyPitchFamily(
  pitch: PitchArsenalItem,
  effectiveHbIn: number,
  effectiveIvbIn: number,
): PitchTrailFamily {
  return classifyPitchFamilyByIdentity(pitch, effectiveHbIn, effectiveIvbIn);
}

function buildPitchTrailStyle(
  family: PitchTrailFamily,
  effectiveHbIn: number,
  effectiveIvbIn: number,
  velocityMph: number,
  spinRpm: number,
): PitchTrailStyle {
  const baseStyle = BASE_STYLES[family];
  const breakMagnitude = Math.hypot(effectiveHbIn, effectiveIvbIn);
  const breakScale = clamp(breakMagnitude / 26, 0, 1);
  const spinScale = clamp((spinRpm - 1800) / 1600, 0, 1);
  const velocityScale = clamp(velocityMph / 92, 0.8, 1.25);
  return {
    ...baseStyle,
    opacity: clamp(baseStyle.opacity + breakScale * 0.08, 0.4, 0.95),
    widthFt: Number((baseStyle.widthFt + breakScale * 0.055).toFixed(3)),
    markerSpacingFt: Number(
      (baseStyle.markerSpacingFt * (1 - spinScale * 0.22)).toFixed(3),
    ),
    flowSpeed: Number((baseStyle.flowSpeed * velocityScale).toFixed(3)),
  };
}

function toPitchTrailLook(style: PitchTrailStyle): PitchTrailLook {
  return {
    family: style.family,
    color: style.primaryColor,
    accentColor: style.accentColor,
    width: style.widthFt,
  };
}

export const DEFAULT_PITCH_TRAIL_LOOK: PitchTrailLook = toPitchTrailLook(
  BASE_STYLES.OTHER,
);

export function resolvePitchTrailLook(input: PitchTrailLookInput): PitchTrailLook {
  const family = classifyPitchFamilyByIdentity(
    { name: input.name, category: input.category },
    input.horizontalBreakIn,
    input.verticalBreakIn,
  );
  const style = buildPitchTrailStyle(
    family,
    input.horizontalBreakIn,
    input.verticalBreakIn,
    Number.isFinite(input.velocityMph) && (input.velocityMph ?? 0) > 0
      ? (input.velocityMph as number)
      : 93,
    Number.isFinite(input.spinRpm) ? (input.spinRpm as number) : 2400,
  );
  return toPitchTrailLook(style);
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
  const family = classifyPitchFamily(pitch, effectiveHbIn, effectiveIvbIn);
  const path: PitchPath = {
    release,
    plate: [target.x, target.z, 0],
    pfx: [sceneHbIn / 12, effectiveIvbIn / 12],
    flightTime: flightTimeS,
    breakPower: breakPowerForFamily(family),
  };
  const spinRpm = pitch.spin_rpm ?? 2400;
  const style = buildPitchTrailStyle(
    family,
    effectiveHbIn,
    effectiveIvbIn,
    velocityMph,
    spinRpm,
  );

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
