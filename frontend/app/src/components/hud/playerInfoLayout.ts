import { resolveBatterSide } from '../gamefield/battingMath';

export type PlayerInfoBoxSide = 'left' | 'right';
export type PlayerInfoSlideDirection = 'left' | 'right';

export interface BatterHandednessStateProfile {
  handedness: 'R' | 'L';
  batterSide: PlayerInfoBoxSide;
  pitcherSide: PlayerInfoBoxSide;
  batterSlideDirection: PlayerInfoSlideDirection;
  pitcherSlideDirection: PlayerInfoSlideDirection;
}

/**
 * State profiles keyed by the batter's effective bat side.
 * A right-handed batter stands on the left side of the screen, so the batter
 * info box mirrors that (left) and the pitcher box takes the opposite side.
 */
export const BATTER_HANDEDNESS_STATE_PROFILES: Record<
  'R' | 'L',
  BatterHandednessStateProfile
> = {
  R: {
    handedness: 'R',
    batterSide: 'left',
    pitcherSide: 'right',
    batterSlideDirection: 'left',
    pitcherSlideDirection: 'right',
  },
  L: {
    handedness: 'L',
    batterSide: 'right',
    pitcherSide: 'left',
    batterSlideDirection: 'right',
    pitcherSlideDirection: 'left',
  },
};

/** Resolves the box layout profile from batter handedness (and pitcher hand for switch hitters). */
export function resolveBatterHandednessStateProfile(
  handedness?: string | null,
  pitcherThrows?: string | null,
): BatterHandednessStateProfile {
  return BATTER_HANDEDNESS_STATE_PROFILES[
    resolveBatterSide(handedness, pitcherThrows)
  ];
}

/** Distance to slide a box completely past the nearest screen edge. */
export function resolveInfoBoxHiddenOffset(
  side: PlayerInfoBoxSide,
  boxWidth: number,
): number {
  const slideDistance = Math.max(0, boxWidth) + 24;
  return side === 'left' ? -slideDistance : slideDistance;
}
