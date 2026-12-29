/**
 * pitchSelectorState.ts
 * Pure state manager logic and transitions for PitchSelectorWidget.
 */

import type { PitchAnimation, PitchArsenalItem } from '../../types/api';
import { getZoneNominalTarget } from '../../services/gamedayMath';
import {
  getPitchStarTierStyle,
  resolvePitchRatingState,
  starQuartersToStars,
  type PitchRatingState,
  type PitchStarTier,
} from '../../services/pitchRatingModel';
import { resolvePitchAnimation } from '../common/pitchAnimationResolver';

export const SIDE_PITCH_SELECTOR_PREVIOUS_WIDTH = 260;
export const SIDE_PITCH_SELECTOR_MAX_WIDTH = Math.round(
  Math.round(SIDE_PITCH_SELECTOR_PREVIOUS_WIDTH * (1 - 0.33)) * 1.2,
); // 209px (+20% over 174px)
export const SIDE_PITCH_SELECTOR_MIN_WIDTH = 120;

export type WidgetViewMode = 'chips' | 'timing';

export const HOLD_TO_SELECT_MS = 550;

export type PitchSelectionStage = 'idle' | 'armed' | 'confirming';

export interface PitchSelectionState {
  stage: PitchSelectionStage;
  armedPitchName: string | null;
}

export const INITIAL_PITCH_SELECTION_STATE: PitchSelectionState = {
  stage: 'idle',
  armedPitchName: null,
};

export function armPitchSelection(
  _state: PitchSelectionState,
  clickedPitchName: string,
): PitchSelectionState {
  if (!clickedPitchName) return INITIAL_PITCH_SELECTION_STATE;
  return {
    stage: 'armed',
    armedPitchName: clickedPitchName,
  };
}

export function armAndBeginPitchHold(
  state: PitchSelectionState,
  pressedPitchName: string,
): PitchSelectionState {
  return beginPitchHold(
    armPitchSelection(state, pressedPitchName),
    pressedPitchName,
  );
}

export function beginPitchHold(
  state: PitchSelectionState,
  pressedPitchName: string,
): PitchSelectionState {
  if (
    state.stage !== 'armed' ||
    !state.armedPitchName ||
    state.armedPitchName !== pressedPitchName
  ) {
    return state;
  }
  return {
    stage: 'confirming',
    armedPitchName: state.armedPitchName,
  };
}

export function cancelPitchHold(
  state: PitchSelectionState,
  pressedPitchName?: string,
): PitchSelectionState {
  if (state.stage !== 'confirming' || !state.armedPitchName) return state;
  if (pressedPitchName != null && pressedPitchName !== state.armedPitchName) {
    return state;
  }
  return {
    stage: 'armed',
    armedPitchName: state.armedPitchName,
  };
}

export function canConfirmPitchHold(
  state: PitchSelectionState,
  heldPitchName: string,
): boolean {
  return (
    state.stage === 'confirming' &&
    Boolean(state.armedPitchName) &&
    state.armedPitchName === heldPitchName
  );
}

export function completePitchHold(
  state: PitchSelectionState,
  heldPitchName: string,
): PitchSelectionState {
  if (!canConfirmPitchHold(state, heldPitchName)) return state;
  return INITIAL_PITCH_SELECTION_STATE;
}

export function resetPitchSelection(): PitchSelectionState {
  return INITIAL_PITCH_SELECTION_STATE;
}

export function isPitchHoldComplete(
  elapsedMs: number,
  thresholdMs: number = HOLD_TO_SELECT_MS,
): boolean {
  return Number.isFinite(elapsedMs) && elapsedMs >= thresholdMs;
}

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
 * If currently in 'timing' mode and the selected pitch is not in the pitcher's arsenal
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
  if (!isValid && currentMode === 'timing') {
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
  starQuarters: number;
  stars: number;
  barPct: number;
  tier: PitchStarTier;
  borderColor: string;
  tierColor: string;
  velocityDisplay: string;
  breakRating: number;
  breakDisplay: string;
  animation: PitchAnimation | null;
}

/**
 * Builds the info-panel rows from the persistent pitch rating state (or its
 * deterministic baseline), using the shared star/tier palette.
 */
export function buildPitchInfoRows(
  arsenal: PitchArsenalItem[] | null | undefined,
  options: {
    pitchRatings?: Record<string, PitchRatingState>;
    pitcherControl?: number;
  } = {},
): PitchInfoRow[] {
  const fallbackControl = options.pitcherControl ?? 75;

  return (arsenal ?? []).map((item) => {
    const rating = resolvePitchRatingState(
      item,
      options.pitchRatings?.[item.name],
      fallbackControl,
    );
    const tierStyle = getPitchStarTierStyle(rating.starQuarters);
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
      starQuarters: rating.starQuarters,
      stars: starQuartersToStars(rating.starQuarters),
      barPct: rating.barPct,
      tier: tierStyle.tier,
      borderColor: tierStyle.border,
      tierColor: tierStyle.text,
      velocityDisplay,
      breakRating,
      breakDisplay,
      animation: resolvePitchAnimation(item),
    };
  });
}
