/**
 * pitchSelectorState.ts
 * Pure state manager logic and transitions for PitchSelectorWidget.
 */

import type { PitchArsenalItem } from '../../types/api';
import { getZoneNominalTarget } from '../../services/gamedayMath';
import {
  calculateCombinedEffectiveCommand,
  computeBaselineEffectiveness,
} from '../../services/effectivenessModel';

export const SIDE_PITCH_SELECTOR_PREVIOUS_WIDTH = 260;
export const SIDE_PITCH_SELECTOR_MAX_WIDTH = Math.round(
  Math.round(SIDE_PITCH_SELECTOR_PREVIOUS_WIDTH * (1 - 0.33)) * 1.2,
); // 209px (+20% over 174px)
export const SIDE_PITCH_SELECTOR_MIN_WIDTH = 120;

export type WidgetViewMode = 'chips' | 'throw';

/**
 * Resolves the initial view mode for the pitch selector widget.
 * By design, the widget displays only the arsenal chips list initially so the player
 * can pick a pitch. The Throw button is hidden until a pitch chip is tapped.
 */
export function resolveInitialWidgetViewMode(
  _selectedPitchName?: string | null,
  _arsenalPitchNames?: string[] | null,
  initialMode?: WidgetViewMode,
): WidgetViewMode {
  return initialMode ?? 'chips';
}

/**
 * Checks whether user is allowed to switch views or select pitches,
 * guarding against pending actions or disabled states.
 */
export function canSwitchOrSelectPitch(
  disabled?: boolean,
  isActionPending?: boolean,
): boolean {
  return !disabled && !isActionPending;
}

/**
 * Determines whether the widget should reset view mode back to 'chips'
 * after a pitch execution finishes (when actionPending transitions from true to false).
 */
export function shouldResetToChipsOnPitchComplete(
  wasActionPending: boolean,
  isActionPending: boolean,
): boolean {
  return wasActionPending && !isActionPending;
}

/**
 * Synchronizes view mode when pitcher repertoire or active pitcher updates.
 * If currently in 'throw' mode and the selected pitch is not in the pitcher's arsenal
 * (e.g. relief pitcher entered who does not throw the pitch), falls back to 'chips' mode.
 */
export function resolveUpdatedWidgetViewMode(
  currentMode: WidgetViewMode,
  selectedPitchName: string | null | undefined,
  arsenalPitchNames?: string[] | null,
): WidgetViewMode {
  const isValid = Boolean(
    selectedPitchName &&
    arsenalPitchNames &&
    arsenalPitchNames.includes(selectedPitchName),
  );
  if (!isValid && currentMode === 'throw') {
    return 'chips';
  }
  return currentMode;
}

const SHORT_PITCH_NAME_MAP: Record<string, string> = {
  '4-seam fastball': '4SFB',
  'four-seam fastball': '4SFB',
  '4-seam': '4SFB',
  '2-seam fastball': '2-Seam',
  'two-seam fastball': '2-Seam',
  '2-seam': '2-Seam',
  'spin monster sweeper': 'Sweeper',
  'power sinker': 'Sinker',
  'spike curveball': 'Curveball',
  'split-finger fastball': 'Splitter',
  'circle changeup': 'Changeup',
};

/**
 * Shortens verbose pitch names for compact HUD display while leaving canonical
 * backend pitch identifiers untouched for API calls.
 */
export function formatShortPitchName(pitchName?: string | null): string {
  const raw = String(pitchName ?? '').trim();
  if (!raw) return 'PITCH';
  const mapped = SHORT_PITCH_NAME_MAP[raw.toLowerCase()];
  if (mapped) return mapped;
  return raw
    .replace(/^(Spin Monster|Power|Spike|Heavy|Hard|Circle)\s+/i, '')
    .replace(/\s+Fastball$/i, '')
    .trim();
}

export interface PitchMenuBadge {
  label: string;
  value: string;
}

/**
 * Resolves the side-container badge directly from the pitch object returned by the backend.
 */
export function resolvePitchMenuBadge(item: {
  menu_badge?: PitchMenuBadge | null;
  velocity_display?: string | null;
  velocity_min_mph?: number | null;
  velocity_max_mph?: number | null;
  velocity_mph?: number | null;
}): PitchMenuBadge {
  if (item.menu_badge?.label && item.menu_badge?.value !== undefined) {
    return item.menu_badge;
  }
  if (item.velocity_display) {
    return { label: 'VEL', value: item.velocity_display };
  }
  if (
    item.velocity_min_mph !== undefined &&
    item.velocity_min_mph !== null &&
    item.velocity_max_mph !== undefined &&
    item.velocity_max_mph !== null
  ) {
    return {
      label: 'VEL',
      value: `${Math.round(item.velocity_min_mph)}–${Math.round(item.velocity_max_mph)} mph`,
    };
  }
  if (item.velocity_mph !== undefined && item.velocity_mph !== null) {
    const v = Math.round(item.velocity_mph);
    return { label: 'VEL', value: `${v - 2}–${v + 2} mph` };
  }
  return { label: 'VEL', value: '--' };
}

export type PitchMedalTier = 'COMMON' | 'BRONZE' | 'SILVER' | 'GOLD' | 'DIAMOND';

export interface PitchMedalStyle {
  tier: PitchMedalTier;
  text: string;
  border: string;
  bg: string;
  glow?: string;
}

export const PITCH_MEDAL_PALETTE: Record<PitchMedalTier, Omit<PitchMedalStyle, 'tier'>> = {
  COMMON: {
    text: '#9CA3AF',
    border: 'rgba(107, 114, 128, 0.55)',
    bg: 'rgba(75, 85, 99, 0.25)',
  },
  BRONZE: {
    text: '#D97706',
    border: 'rgba(180, 83, 9, 0.5)',
    bg: 'rgba(120, 53, 15, 0.25)',
  },
  SILVER: {
    text: '#94A3B8',
    border: '#727983ff',
    bg: 'rgba(51, 65, 85, 0.45)',
  },
  GOLD: {
    text: '#FACC15',
    border: 'rgba(234, 179, 8, 0.6)',
    bg: 'rgba(161, 98, 7, 0.25)',
  },
  DIAMOND: {
    text: '#22D3EE',
    border: '#38BDF8',
    bg: 'rgba(6, 182, 212, 0.22)',
    glow: '0px 0px 10px rgba(34, 211, 238, 0.38)',
  },
};

export function getPitchMedalTier(rating: number): PitchMedalTier {
  if (rating >= 90) return 'DIAMOND';
  if (rating >= 80) return 'GOLD';
  if (rating >= 70) return 'SILVER';
  if (rating >= 60) return 'BRONZE';
  return 'COMMON';
}

export function getPitchMedalStyle(rating: number): PitchMedalStyle {
  const tier = getPitchMedalTier(rating);
  return { tier, ...PITCH_MEDAL_PALETTE[tier] };
}

export function getPitchMedalBorderColor(rating: number): string {
  return getPitchMedalStyle(rating).border;
}

export function formatPitchLevelBadge(rating: number): {
  level: number;
  tierLabel: PitchMedalTier;
} {
  return {
    level: Math.round(rating),
    tierLabel: getPitchMedalTier(rating),
  };
}

/**
 * Resolves a strategy recommended_zone label to its specific nominal Statcast
 * target. Zone labels are handedness-relative ("in"/"away" are relative to the
 * batter), so left-handed batters mirror the horizontal coordinate.
 */
export function resolveRecommendedTarget(
  zone: string | null | undefined,
  batterSide: 'R' | 'L' = 'R',
): { x: number; z: number } | null {
  if (!zone) return null;
  const normalized = String(zone).trim().toLowerCase().replace(/_/g, '-');
  const nominal = getZoneNominalTarget(normalized);
  if (!Number.isFinite(nominal.x) || !Number.isFinite(nominal.z)) return null;
  return {
    x: nominal.x === 0
      ? 0
      : batterSide === 'L'
        ? -nominal.x
        : nominal.x,
    z: nominal.z,
  };
}

export interface SidePitchSelectorLayoutInput {
  batterSide: 'R' | 'L';
  strikeZoneLeft: number;
  strikeZoneRight: number;
  screenWidth: number;
  maxWidth: number;
  minWidth: number;
}

export interface SidePitchSelectorLayout {
  onLeft: boolean;
  width: number;
  left: number;
  show: boolean;
}

/**
 * Places the side pitch selector on the side opposite the batter's box:
 * RHB (left box) -> selector on the right; LHB (right box) -> selector on the left.
 */
export function resolveSidePitchSelectorLayout(
  input: SidePitchSelectorLayoutInput,
): SidePitchSelectorLayout {
  const onLeft = input.batterSide === 'L';
  const availableWidth = onLeft
    ? input.strikeZoneLeft - 24
    : input.screenWidth - input.strikeZoneRight - 24;
  const width = Math.max(0, Math.min(input.maxWidth, availableWidth));
  const show = width >= input.minWidth;
  const left = onLeft
    ? Math.max(12, input.strikeZoneLeft - 12 - width)
    : input.strikeZoneRight + 12;
  return { onLeft, width, left, show };
}

export interface PitchInfoRow {
  name: string;
  shortName: string;
  level: number;
  tier: PitchMedalTier;
  borderColor: string;
  tierColor: string;
  velocityDisplay: string;
  breakRating: number;
  breakDisplay: string;
}

/**
 * Builds the info-panel rows using the same effective-command/tier math as
 * the arsenal chip border colors, so the info button always matches the chip.
 */
export function buildPitchInfoRows(
  arsenal: PitchArsenalItem[] | null | undefined,
  options: {
    pitchEffectiveness?: Record<string, number>;
    confidencePct?: number;
    pitcherControl?: number;
  } = {},
): PitchInfoRow[] {
  const confidence = options.confidencePct ?? 50;
  const fallbackControl = options.pitcherControl ?? 75;

  return (arsenal ?? []).map((item) => {
    const effectiveness =
      options.pitchEffectiveness?.[item.name] ??
      computeBaselineEffectiveness(
        item.velocity_mph ?? 93,
        item.break_rating ?? 75,
        item.spin_rpm ?? 2400,
        item.control_rating ?? 75,
      );
    const baseCmd = item.command ?? item.control_rating ?? fallbackControl;
    const effCmd = calculateCombinedEffectiveCommand(
      baseCmd,
      confidence,
      effectiveness,
      item.id || item.name,
    );
    const tier = getPitchMedalTier(effCmd);
    const medal = PITCH_MEDAL_PALETTE[tier];
    const velocityDisplay = resolvePitchMenuBadge(item).value;
    const breakRating = Math.round(item.break_rating ?? 0);
    const hb = item.horizontal_break_in;
    const ivb = item.induced_vertical_break_in;
    const movement =
      typeof hb === 'number' && typeof ivb === 'number'
        ? `HB ${hb >= 0 ? '+' : ''}${hb.toFixed(1)}" / IVB ${ivb >= 0 ? '+' : ''}${ivb.toFixed(1)}"`
        : '';
    const breakDisplay = movement
      ? `${breakRating} (${movement})`
      : `${breakRating}`;

    return {
      name: item.name,
      shortName: formatShortPitchName(item.name),
      level: Math.round(effCmd),
      tier,
      borderColor: medal.border,
      tierColor: medal.text,
      velocityDisplay,
      breakRating,
      breakDisplay,
    };
  });
}
