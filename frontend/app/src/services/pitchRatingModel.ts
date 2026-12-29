import type { PitchArsenalItem } from '../types/api';
import {
  calculateCombinedEffectiveCommand,
  calculateEffectivenessDelta,
  computeBaselineEffectiveness,
} from './effectivenessModel';

export const MIN_STAR_QUARTERS = 4; // 1.00 stars
export const MAX_STAR_QUARTERS = 20; // 5.00 stars
export const STAR_BAR_DELTA_SCALE = 6.6;

export interface PitchRatingState {
  /** Quarter-star units: 4 = 1.00★, 20 = 5.00★. */
  starQuarters: number;
  /** Progress toward the next quarter-star, 0–100. */
  barPct: number;
}

export type PitchStarTier =
  | 'POOR'
  | 'BELOW AVERAGE'
  | 'AVERAGE'
  | 'ABOVE AVERAGE'
  | 'GOOD'
  | 'ELITE';

export interface PitchStarTierStyle {
  tier: PitchStarTier;
  text: string;
  border: string;
  bg: string;
  glow?: string;
}

const NEUTRAL_PITCH_STAR_STYLE = {
  text: '#E2E8F0',
  border: 'rgba(226, 232, 240, 0.42)',
  bg: 'rgba(226, 232, 240, 0.10)',
} as const;

export const PITCH_STAR_TIER_PALETTE: Record<
  PitchStarTier,
  Omit<PitchStarTierStyle, 'tier'>
> = {
  POOR: { ...NEUTRAL_PITCH_STAR_STYLE },
  'BELOW AVERAGE': { ...NEUTRAL_PITCH_STAR_STYLE },
  AVERAGE: { ...NEUTRAL_PITCH_STAR_STYLE },
  'ABOVE AVERAGE': { ...NEUTRAL_PITCH_STAR_STYLE },
  GOOD: { ...NEUTRAL_PITCH_STAR_STYLE },
  ELITE: { ...NEUTRAL_PITCH_STAR_STYLE },
};

export function clampNumber(value: number, min: number, max: number): number {
  if (!Number.isFinite(value)) return min;
  return Math.max(min, Math.min(max, value));
}

function roundTo(value: number, places = 2): number {
  const factor = 10 ** places;
  return Math.round(value * factor) / factor;
}

export function effCmdToStarQuarters(effCmd: number): number {
  const stars = clampNumber((effCmd - 40) / 10, 1, 5);
  return Math.round(clampNumber(stars * 4, MIN_STAR_QUARTERS, MAX_STAR_QUARTERS));
}

export function resolveBaselinePitchRating(
  item: PitchArsenalItem,
  pitcherControl: number = 75,
): PitchRatingState {
  const effectiveness = computeBaselineEffectiveness(
    item.velocity_mph ?? 93,
    item.break_rating ?? 75,
    item.spin_rpm ?? 2400,
    item.control_rating ?? 75,
  );
  const baseCmd = item.command ?? item.control_rating ?? pitcherControl;
  const effCmd = calculateCombinedEffectiveCommand(
    baseCmd,
    50,
    effectiveness,
    item.id || item.name,
  );
  return {
    starQuarters: effCmdToStarQuarters(effCmd),
    barPct: roundTo(clampNumber(effectiveness, 0, 100), 2),
  };
}

export function resolvePitchRatingState(
  item: PitchArsenalItem,
  stored: PitchRatingState | null | undefined,
  pitcherControl: number = 75,
): PitchRatingState {
  if (
    stored &&
    Number.isFinite(stored.starQuarters) &&
    Number.isFinite(stored.barPct)
  ) {
    return {
      starQuarters: Math.round(
        clampNumber(stored.starQuarters, MIN_STAR_QUARTERS, MAX_STAR_QUARTERS),
      ),
      barPct: roundTo(clampNumber(stored.barPct, 0, 100), 2),
    };
  }
  return resolveBaselinePitchRating(item, pitcherControl);
}

/**
 * Applies a bar percentage delta, converting each complete 100% into +0.25★.
 * At 5★ positive overflow is discarded and the bar caps at 100%; at 1★ negative
 * overflow is discarded and the bar caps at 0%.
 */
export function applyStarBarDelta(
  state: PitchRatingState,
  deltaPct: number,
): PitchRatingState {
  const currentQuarters = Math.round(
    clampNumber(state.starQuarters, MIN_STAR_QUARTERS, MAX_STAR_QUARTERS),
  );
  const currentBar = clampNumber(state.barPct, 0, 100);
  const delta = Number.isFinite(deltaPct) ? deltaPct : 0;
  const total = currentBar + delta;
  const steps = Math.floor(total / 100);
  let quarters = currentQuarters + steps;
  let barPct = total - steps * 100;

  if (quarters > MAX_STAR_QUARTERS) {
    quarters = MAX_STAR_QUARTERS;
    barPct = 100;
  } else if (quarters < MIN_STAR_QUARTERS) {
    quarters = MIN_STAR_QUARTERS;
    barPct = 0;
  }

  return {
    starQuarters: quarters,
    barPct: roundTo(clampNumber(barPct, 0, 100), 2),
  };
}

export function starQuartersToStars(starQuarters: number): number {
  return (
    Math.round(
      clampNumber(starQuarters, MIN_STAR_QUARTERS, MAX_STAR_QUARTERS),
    ) / 4
  );
}

export function starQuartersToEffectiveness(starQuarters: number): number {
  return roundTo(
    clampNumber(
      clampNumber(starQuarters, MIN_STAR_QUARTERS, MAX_STAR_QUARTERS) * 5,
      0,
      100,
    ),
    2,
  );
}

export function getPitchStarTier(starQuarters: number): PitchStarTier {
  const stars = starQuartersToStars(starQuarters);
  if (stars <= 1.5) return 'POOR';
  if (stars <= 2.25) return 'BELOW AVERAGE';
  if (stars <= 3.25) return 'AVERAGE';
  if (stars <= 3.75) return 'ABOVE AVERAGE';
  if (stars <= 4.5) return 'GOOD';
  return 'ELITE';
}

export function getPitchStarTierStyle(
  starQuarters: number,
): PitchStarTierStyle {
  const tier = getPitchStarTier(starQuarters);
  return { tier, ...PITCH_STAR_TIER_PALETTE[tier] };
}

export function isStrikeoutPitchResult(
  atBatEnded: boolean,
  pitchResult: string,
): boolean {
  if (!atBatEnded) return false;
  const result = String(pitchResult || '').toUpperCase();
  return result === 'SWINGING_STRIKE' || result === 'CALLED_STRIKE';
}

export interface StarBarDeltaOptions {
  currentStaminaPct?: number;
  pitchConfidence?: number;
  isStrikeout?: boolean;
}

/**
 * Bar delta on the 0–100% star-progress scale. Reuses the existing outcome
 * ordering, stamina multiplier, and low-confidence drag scaled by 6.6.
 * A strikeout uses the same +33% base for either swinging or called third
 * strikes without modifying the recorded pitch_result.
 */
export function calculateStarBarDelta(
  pitchResult: string,
  options: StarBarDeltaOptions = {},
): number {
  const barResult = options.isStrikeout ? 'SWINGING_STRIKE' : pitchResult;
  const baseDelta = calculateEffectivenessDelta(
    barResult,
    options.currentStaminaPct ?? 100,
    options.pitchConfidence,
  );
  return roundTo(baseDelta * STAR_BAR_DELTA_SCALE, 2);
}
