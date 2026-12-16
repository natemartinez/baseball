/**
 * plateMatchupState.ts
 * Pure state, timing, and geometry helpers for the centered Plate Matchup overlay.
 */

export const PLATE_MATCHUP_PREVIOUS_HEIGHT = 110;
export const PLATE_MATCHUP_HEIGHT = Math.round(PLATE_MATCHUP_PREVIOUS_HEIGHT * (1 - 0.33)); // 74px (-33%)

export function computePlateMatchupTop(
  strikeZoneTop: number,
  matchupHeight: number = PLATE_MATCHUP_HEIGHT,
  gapPx: number = 96,
): number {
  return Math.max(12, strikeZoneTop - matchupHeight - gapPx);
}

export const PLATE_MATCHUP_TIMING = {
  quickInfoHoldMs: 1600,
  fadeMs: 400,
  winnerHoldMs: 1800,
} as const;

export type PlateMatchupSection = 'HIDDEN' | 'QUICK_PLAYER_INFO' | 'MATCHUP_WINNER';

export interface PlateMatchupPhaseState {
  activeSection: PlateMatchupSection;
  quickInfoOpacity: number;
  winnerOpacity: number;
}

export interface AtBatKeyInput {
  inning?: number;
  top_bottom?: string;
  outs?: number;
  current_batter?: { id?: number | string; name?: string } | null;
  current_pitcher?: { id?: number | string; name?: string } | null;
}

export function buildAtBatKey(gameState?: AtBatKeyInput | null): string | null {
  if (!gameState || !gameState.current_batter) {
    return null;
  }
  const batterKey = gameState.current_batter.id ?? gameState.current_batter.name ?? 'batter';
  const pitcherKey = gameState.current_pitcher?.id ?? gameState.current_pitcher?.name ?? 'pitcher';
  return `${gameState.inning ?? 1}:${gameState.top_bottom ?? 'TOP'}:${gameState.outs ?? 0}:${batterKey}:${pitcherKey}`;
}

export function resolvePlateMatchupPhase(elapsedMs: number): PlateMatchupPhaseState {
  const { quickInfoHoldMs, fadeMs, winnerHoldMs } = PLATE_MATCHUP_TIMING;
  const t = Math.max(0, elapsedMs);

  const crossFadeStart = quickInfoHoldMs;
  const crossFadeEnd = crossFadeStart + fadeMs;
  const winnerFadeStart = crossFadeEnd + winnerHoldMs;
  const totalEnd = winnerFadeStart + fadeMs;

  if (t < crossFadeStart) {
    return {
      activeSection: 'QUICK_PLAYER_INFO',
      quickInfoOpacity: 1,
      winnerOpacity: 0,
    };
  }

  if (t < crossFadeEnd) {
    const u = (t - crossFadeStart) / Math.max(1, fadeMs);
    return {
      activeSection: u < 0.5 ? 'QUICK_PLAYER_INFO' : 'MATCHUP_WINNER',
      quickInfoOpacity: Math.max(0, 1 - u),
      winnerOpacity: Math.min(1, u),
    };
  }

  if (t < winnerFadeStart) {
    return {
      activeSection: 'MATCHUP_WINNER',
      quickInfoOpacity: 0,
      winnerOpacity: 1,
    };
  }

  if (t < totalEnd) {
    const u = (t - winnerFadeStart) / Math.max(1, fadeMs);
    return {
      activeSection: 'MATCHUP_WINNER',
      quickInfoOpacity: 0,
      winnerOpacity: Math.max(0, 1 - u),
    };
  }

  return {
    activeSection: 'HIDDEN',
    quickInfoOpacity: 0,
    winnerOpacity: 0,
  };
}
