import type { TimingTier } from '../../types/api';
import { STRIKE_ZONES } from '../../types/api';
import {
  CHASE_BORDER_FT,
  SHADOW_BORDER_FT,
  ZONE_X_MAX,
  ZONE_X_MIN,
  getExecutedRadiusInches,
  getMaxErrorRadiusInches,
  resolveZoneBounds,
} from '../../services/gamedayMath';
import {
  mirrorChaseHorizontalForSide,
  mirrorZoneIdForSide,
  type BatterHeatSide,
} from './strikeZoneHeatmap';

// ─── Shared Strike Zone Grid Geometry ────────────────────────────────────────

/** Square edge length of the 3×3 strike zone (kept 1:1). */
export const STRIKE_ZONE_SIZE = 190;
export const STRIKE_ZONE_GRID_PAD_PX = 2;
export const STRIKE_ZONE_GRID_BOX_PAD = 6;
export const STRIKE_ZONE_GRID_BOX_GAP = 4;
export const STRIKE_ZONE_CHASE_H = 26;
export const STRIKE_ZONE_CHASE_V = 28;
export const STRIKE_ZONE_CONTAINER_PAD = 14;
export const STRIKE_ZONE_CLOUD_PAD_PX = 64;

export const STRIKE_ZONE_INNER_LEFT =
  STRIKE_ZONE_GRID_BOX_PAD + STRIKE_ZONE_CHASE_V + STRIKE_ZONE_GRID_BOX_GAP;
export const STRIKE_ZONE_INNER_TOP =
  STRIKE_ZONE_GRID_BOX_PAD + STRIKE_ZONE_CHASE_H + STRIKE_ZONE_GRID_BOX_GAP;
export const STRIKE_ZONE_GRID_WIDTH =
  STRIKE_ZONE_GRID_BOX_PAD * 2 +
  STRIKE_ZONE_CHASE_V * 2 +
  STRIKE_ZONE_GRID_BOX_GAP * 2 +
  STRIKE_ZONE_SIZE;
export const STRIKE_ZONE_GRID_HEIGHT =
  STRIKE_ZONE_GRID_BOX_PAD * 2 +
  STRIKE_ZONE_CHASE_H * 2 +
  STRIKE_ZONE_GRID_BOX_GAP * 2 +
  STRIKE_ZONE_SIZE;

/** Rendered height while the pitch summary is hidden: grid box plus container padding. */
export const STRIKE_ZONE_WIDGET_SIZE =
  STRIKE_ZONE_GRID_HEIGHT + STRIKE_ZONE_CONTAINER_PAD * 2;

/** Rendered width of the 3x3 strike zone before any overlay scale. */
export const STRIKE_ZONE_GRID_SIZE = STRIKE_ZONE_SIZE;

/** Rendered width of the whole widget, including chase strips and container padding. */
export const STRIKE_ZONE_WIDGET_WIDTH =
  STRIKE_ZONE_GRID_WIDTH + STRIKE_ZONE_CONTAINER_PAD * 2;

/** Distance from the widget's top to the bottom edge of the 3x3 grid (unscaled). */
export const STRIKE_ZONE_GRID_BOTTOM_OFFSET =
  STRIKE_ZONE_CONTAINER_PAD + STRIKE_ZONE_INNER_TOP + STRIKE_ZONE_SIZE;

/** Inner 3x3 content size, excluding the 2px inner padding. */
export const STRIKE_ZONE_GRID_CONTENT_SIZE =
  STRIKE_ZONE_SIZE - STRIKE_ZONE_GRID_PAD_PX * 2;

/** Distance from the widget's top to the 3x3 content top (unscaled). */
export const STRIKE_ZONE_GRID_CONTENT_TOP =
  STRIKE_ZONE_CONTAINER_PAD + STRIKE_ZONE_INNER_TOP + STRIKE_ZONE_GRID_PAD_PX;

export const STRIKE_ZONE_CONTENT_LEFT =
  STRIKE_ZONE_INNER_LEFT + STRIKE_ZONE_GRID_PAD_PX;
export const STRIKE_ZONE_CONTENT_RIGHT =
  STRIKE_ZONE_CONTENT_LEFT + STRIKE_ZONE_GRID_CONTENT_SIZE;
export const STRIKE_ZONE_CONTENT_TOP =
  STRIKE_ZONE_INNER_TOP + STRIKE_ZONE_GRID_PAD_PX;
export const STRIKE_ZONE_CONTENT_BOTTOM =
  STRIKE_ZONE_CONTENT_TOP + STRIKE_ZONE_GRID_CONTENT_SIZE;

const EDGE_BAND_PX = STRIKE_ZONE_GRID_PAD_PX + STRIKE_ZONE_GRID_BOX_GAP;
export const STRIKE_ZONE_CLOUD_SIZE =
  STRIKE_ZONE_SIZE + STRIKE_ZONE_CLOUD_PAD_PX * 2;
export const PX_PER_INCH_X = STRIKE_ZONE_GRID_CONTENT_SIZE / 17;

/**
 * Computes vertical pixels per Statcast inch for the active batter's
 * `(szBot, szTop)` strike zone, falling back cleanly to `[1.50, 3.50]`.
 */
export function computePxPerInchY(
  szBot?: number | null,
  szTop?: number | null,
): number {
  const [zoneBot, zoneTop] = resolveZoneBounds(szBot, szTop);
  return STRIKE_ZONE_GRID_CONTENT_SIZE / ((zoneTop - zoneBot) * 12);
}

/**
 * Computes base and executed glove error radii in SVG pixels, scaling the
 * vertical radius against the batter's per-batter zone height.
 */
export function computeGloveErrorRadiiPx(
  effectiveCommand: number,
  timingTier?: TimingTier,
  executedRadiusInches?: number,
  szBot?: number | null,
  szTop?: number | null,
): {
  baseRadiusIn: number;
  execRadiusIn: number;
  rxBase: number;
  ryBase: number;
  rxExec: number;
  ryExec: number;
} {
  const pxPerInchY = computePxPerInchY(szBot, szTop);
  const baseRadiusIn = getMaxErrorRadiusInches(effectiveCommand);
  const execRadiusIn =
    executedRadiusInches ??
    (timingTier
      ? getExecutedRadiusInches(baseRadiusIn, timingTier)
      : baseRadiusIn);
  return {
    baseRadiusIn,
    execRadiusIn,
    rxBase: baseRadiusIn * PX_PER_INCH_X,
    ryBase: baseRadiusIn * pxPerInchY,
    rxExec: execRadiusIn * PX_PER_INCH_X,
    ryExec: execRadiusIn * pxPerInchY,
  };
}

/**
 * Maps a grid-box touch X to unmirrored Statcast X in catcher world space
 * (`+X` = catcher's right).
 */
export function gridToStatcastX(lx: number): number {
  const stripOuter = STRIKE_ZONE_GRID_BOX_PAD;
  const stripInner = STRIKE_ZONE_GRID_BOX_PAD + STRIKE_ZONE_CHASE_V;

  if (lx < stripOuter) {
    const t = (stripOuter - lx) / STRIKE_ZONE_GRID_BOX_PAD;
    return ZONE_X_MIN - CHASE_BORDER_FT - t * SHADOW_BORDER_FT;
  }
  if (lx < stripInner) {
    const t = (lx - stripOuter) / STRIKE_ZONE_CHASE_V;
    return (
      ZONE_X_MIN -
      CHASE_BORDER_FT +
      t * (CHASE_BORDER_FT - SHADOW_BORDER_FT)
    );
  }
  if (lx < STRIKE_ZONE_CONTENT_LEFT) {
    const t = (lx - stripInner) / EDGE_BAND_PX;
    return ZONE_X_MIN - SHADOW_BORDER_FT + t * SHADOW_BORDER_FT;
  }
  if (lx <= STRIKE_ZONE_CONTENT_RIGHT) {
    return (
      ZONE_X_MIN +
      ((lx - STRIKE_ZONE_CONTENT_LEFT) / STRIKE_ZONE_GRID_CONTENT_SIZE) *
        (ZONE_X_MAX - ZONE_X_MIN)
    );
  }

  const rightShadowStart = STRIKE_ZONE_CONTENT_RIGHT;
  const rightStripStart = rightShadowStart + EDGE_BAND_PX;
  const rightStripEnd = rightStripStart + STRIKE_ZONE_CHASE_V;
  if (lx < rightStripStart) {
    const t = (lx - rightShadowStart) / EDGE_BAND_PX;
    return ZONE_X_MAX + t * SHADOW_BORDER_FT;
  }
  if (lx < rightStripEnd) {
    const t = (lx - rightStripStart) / STRIKE_ZONE_CHASE_V;
    return (
      ZONE_X_MAX +
      SHADOW_BORDER_FT +
      t * (CHASE_BORDER_FT - SHADOW_BORDER_FT)
    );
  }
  const t = (lx - rightStripEnd) / STRIKE_ZONE_GRID_BOX_PAD;
  return ZONE_X_MAX + CHASE_BORDER_FT + t * SHADOW_BORDER_FT;
}

/** Maps a grid-box touch Y to Statcast Z against `(szBot, szTop)`. */
export function gridToStatcastZ(
  ly: number,
  szBot?: number | null,
  szTop?: number | null,
): number {
  const [zoneBot, zoneTop] = resolveZoneBounds(szBot, szTop);
  const stripOuter = STRIKE_ZONE_GRID_BOX_PAD;
  const stripInner = STRIKE_ZONE_GRID_BOX_PAD + STRIKE_ZONE_CHASE_H;

  if (ly < stripOuter) {
    const t = (stripOuter - ly) / STRIKE_ZONE_GRID_BOX_PAD;
    return zoneTop + CHASE_BORDER_FT + t * SHADOW_BORDER_FT;
  }
  if (ly < stripInner) {
    const t = (ly - stripOuter) / STRIKE_ZONE_CHASE_H;
    return (
      zoneTop + CHASE_BORDER_FT - t * (CHASE_BORDER_FT - SHADOW_BORDER_FT)
    );
  }
  if (ly < STRIKE_ZONE_CONTENT_TOP) {
    const t = (ly - stripInner) / EDGE_BAND_PX;
    return zoneTop + SHADOW_BORDER_FT - t * SHADOW_BORDER_FT;
  }
  if (ly <= STRIKE_ZONE_CONTENT_BOTTOM) {
    return (
      zoneTop -
      ((ly - STRIKE_ZONE_CONTENT_TOP) / STRIKE_ZONE_GRID_CONTENT_SIZE) *
        (zoneTop - zoneBot)
    );
  }

  const bottomShadowStart = STRIKE_ZONE_CONTENT_BOTTOM;
  const bottomStripStart = bottomShadowStart + EDGE_BAND_PX;
  const bottomStripEnd = bottomStripStart + STRIKE_ZONE_CHASE_H;
  if (ly < bottomStripStart) {
    const t = (ly - bottomShadowStart) / EDGE_BAND_PX;
    return zoneBot - t * SHADOW_BORDER_FT;
  }
  if (ly < bottomStripEnd) {
    const t = (ly - bottomStripStart) / STRIKE_ZONE_CHASE_H;
    return (
      zoneBot -
      SHADOW_BORDER_FT -
      t * (CHASE_BORDER_FT - SHADOW_BORDER_FT)
    );
  }
  const t = (ly - bottomStripEnd) / STRIKE_ZONE_GRID_BOX_PAD;
  return zoneBot - CHASE_BORDER_FT - t * SHADOW_BORDER_FT;
}

/**
 * Inverse mapping from unmirrored Statcast `(x, z)` to inner-grid local pixels
 * against `(szBot, szTop)`.
 */
export function statcastToGrid(
  x: number,
  z: number,
  szBot?: number | null,
  szTop?: number | null,
): { x: number; y: number } {
  const [zoneBot, zoneTop] = resolveZoneBounds(szBot, szTop);

  const leftChaseOuter = ZONE_X_MIN - CHASE_BORDER_FT;
  const leftShadowOuter = ZONE_X_MIN - SHADOW_BORDER_FT;
  let px: number;
  if (x < leftChaseOuter) {
    const t = Math.max(
      0,
      Math.min(1, (x - (leftChaseOuter - SHADOW_BORDER_FT)) / SHADOW_BORDER_FT),
    );
    px = -STRIKE_ZONE_INNER_LEFT + t * STRIKE_ZONE_GRID_BOX_PAD;
  } else if (x < leftShadowOuter) {
    const t = (x - leftChaseOuter) / (CHASE_BORDER_FT - SHADOW_BORDER_FT);
    px =
      -STRIKE_ZONE_INNER_LEFT +
      STRIKE_ZONE_GRID_BOX_PAD +
      t * STRIKE_ZONE_CHASE_V;
  } else if (x < ZONE_X_MIN) {
    const t = (x - leftShadowOuter) / SHADOW_BORDER_FT;
    px = -STRIKE_ZONE_GRID_BOX_GAP + t * STRIKE_ZONE_GRID_BOX_GAP;
  } else if (x <= ZONE_X_MAX) {
    px =
      STRIKE_ZONE_GRID_PAD_PX +
      ((x - ZONE_X_MIN) / (ZONE_X_MAX - ZONE_X_MIN)) *
        STRIKE_ZONE_GRID_CONTENT_SIZE;
  } else {
    const rightShadowOuter = ZONE_X_MAX + SHADOW_BORDER_FT;
    const rightChaseOuter = ZONE_X_MAX + CHASE_BORDER_FT;
    if (x < rightShadowOuter) {
      const t = (x - ZONE_X_MAX) / SHADOW_BORDER_FT;
      px = STRIKE_ZONE_SIZE + t * STRIKE_ZONE_GRID_BOX_GAP;
    } else if (x < rightChaseOuter) {
      const t = (x - rightShadowOuter) / (CHASE_BORDER_FT - SHADOW_BORDER_FT);
      px =
        STRIKE_ZONE_SIZE +
        STRIKE_ZONE_GRID_BOX_GAP +
        t * STRIKE_ZONE_CHASE_V;
    } else {
      const t = Math.max(
        0,
        Math.min(1, (x - rightChaseOuter) / SHADOW_BORDER_FT),
      );
      px =
        STRIKE_ZONE_SIZE +
        STRIKE_ZONE_GRID_BOX_GAP +
        STRIKE_ZONE_CHASE_V +
        t * STRIKE_ZONE_GRID_BOX_PAD;
    }
  }

  const topChaseOuter = zoneTop + CHASE_BORDER_FT;
  const topShadowOuter = zoneTop + SHADOW_BORDER_FT;
  const bottomShadowOuter = zoneBot - SHADOW_BORDER_FT;
  const bottomChaseOuter = zoneBot - CHASE_BORDER_FT;
  let py: number;
  if (z > topChaseOuter) {
    const t = Math.max(
      0,
      Math.min(1, (z - topChaseOuter) / SHADOW_BORDER_FT),
    );
    py =
      -STRIKE_ZONE_INNER_TOP +
      STRIKE_ZONE_GRID_BOX_PAD -
      t * STRIKE_ZONE_GRID_BOX_PAD;
  } else if (z > topShadowOuter) {
    const t = (topChaseOuter - z) / (CHASE_BORDER_FT - SHADOW_BORDER_FT);
    py =
      -STRIKE_ZONE_INNER_TOP +
      STRIKE_ZONE_GRID_BOX_PAD +
      t * STRIKE_ZONE_CHASE_H;
  } else if (z > zoneTop) {
    const t = (topShadowOuter - z) / SHADOW_BORDER_FT;
    py = -STRIKE_ZONE_GRID_BOX_GAP + t * STRIKE_ZONE_GRID_BOX_GAP;
  } else if (z >= zoneBot) {
    py =
      STRIKE_ZONE_GRID_PAD_PX +
      ((zoneTop - z) / (zoneTop - zoneBot)) * STRIKE_ZONE_GRID_CONTENT_SIZE;
  } else if (z > bottomShadowOuter) {
    const t = (zoneBot - z) / SHADOW_BORDER_FT;
    py = STRIKE_ZONE_SIZE + t * STRIKE_ZONE_GRID_BOX_GAP;
  } else if (z > bottomChaseOuter) {
    const t = (bottomShadowOuter - z) / (CHASE_BORDER_FT - SHADOW_BORDER_FT);
    py =
      STRIKE_ZONE_SIZE + STRIKE_ZONE_GRID_BOX_GAP + t * STRIKE_ZONE_CHASE_H;
  } else {
    const t = Math.max(
      0,
      Math.min(1, (bottomChaseOuter - z) / SHADOW_BORDER_FT),
    );
    py =
      STRIKE_ZONE_SIZE +
      STRIKE_ZONE_GRID_BOX_GAP +
      STRIKE_ZONE_CHASE_H +
      t * STRIKE_ZONE_GRID_BOX_PAD;
  }

  return { x: px, y: py };
}

// ─── Selector Mirroring Helpers ──────────────────────────────────────────────

const INNER_GRID_LABELS: Record<string, string> = {
  [STRIKE_ZONES.UPPER_IN]: 'Upper-In',
  [STRIKE_ZONES.UPPER_MIDDLE]: 'Upper-Mid',
  [STRIKE_ZONES.UPPER_AWAY]: 'Upper-Away',
  [STRIKE_ZONES.MIDDLE_IN]: 'Mid-In',
  [STRIKE_ZONES.HEART]: 'HEART',
  [STRIKE_ZONES.MIDDLE_AWAY]: 'Mid-Away',
  [STRIKE_ZONES.LOWER_IN]: 'Low-In',
  [STRIKE_ZONES.LOWER_MIDDLE]: 'Low-Mid',
  [STRIKE_ZONES.LOWER_AWAY]: 'Low-Away',
};

const BASE_INNER_GRID: ReadonlyArray<ReadonlyArray<string>> = [
  [STRIKE_ZONES.UPPER_IN, STRIKE_ZONES.UPPER_MIDDLE, STRIKE_ZONES.UPPER_AWAY],
  [STRIKE_ZONES.MIDDLE_IN, STRIKE_ZONES.HEART, STRIKE_ZONES.MIDDLE_AWAY],
  [STRIKE_ZONES.LOWER_IN, STRIKE_ZONES.LOWER_MIDDLE, STRIKE_ZONES.LOWER_AWAY],
];

/**
 * Resolves the 3x3 selector cells in visual catcher-perspective order while
 * returning batter-relative zone IDs (mirroring in/away for LHB).
 */
export function resolveSelectorGridCells(
  batterSide: BatterHeatSide = 'R',
): Array<Array<{ id: string; label: string }>> {
  return BASE_INNER_GRID.map((row) =>
    row.map((visualZoneId) => {
      const id = mirrorZoneIdForSide(visualZoneId, batterSide);
      return { id, label: INNER_GRID_LABELS[id] ?? id };
    }),
  );
}

/** Resolves a selector chase slot (`top`, `bottom`, `left`, `right`) to its batter-relative zone ID. */
export function resolveSelectorChaseZoneId(
  slot: 'top' | 'bottom' | 'left' | 'right',
  batterSide: BatterHeatSide = 'R',
): string {
  if (slot === 'top') return STRIKE_ZONES.CHASE_HIGH;
  if (slot === 'bottom') return STRIKE_ZONES.CHASE_LOW;
  const base =
    slot === 'left' ? STRIKE_ZONES.CHASE_IN : STRIKE_ZONES.CHASE_AWAY;
  return mirrorChaseHorizontalForSide(base, batterSide);
}

/** Resolves a selector chase slot to both its batter-relative zone ID and display label. */
export function resolveSelectorChaseSlot(
  slot: 'top' | 'bottom' | 'left' | 'right',
  batterSide: BatterHeatSide = 'R',
): { zoneId: string; label: string } {
  const zoneId = resolveSelectorChaseZoneId(slot, batterSide);
  const labelMap: Record<string, string> = {
    [STRIKE_ZONES.CHASE_HIGH]: 'CHASE HIGH',
    [STRIKE_ZONES.CHASE_LOW]: 'CHASE LOW',
    [STRIKE_ZONES.CHASE_IN]: 'CHASE\nIN',
    [STRIKE_ZONES.CHASE_AWAY]: 'CHASE\nAWAY',
  };
  return { zoneId, label: labelMap[zoneId] ?? zoneId.toUpperCase() };
}
