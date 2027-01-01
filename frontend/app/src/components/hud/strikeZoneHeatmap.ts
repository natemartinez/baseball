export type ZoneHeatVariant = 'selector' | 'field';
export type BatterHeatSide = 'L' | 'R';
export type CornerQuadrantId = 'top-left' | 'top-right' | 'bottom-left' | 'bottom-right';

export const DEFAULT_ZONE_XWOBA = 0.315;

const XWOBA_NEUTRAL_LOW = 0.310;
const XWOBA_NEUTRAL_HIGH = 0.320;
const XWOBA_COLD_CLAMP = 0.200;
const XWOBA_HOT_CLAMP = 0.480;

const MAX_HEAT_ALPHA: Record<ZoneHeatVariant, number> = {
  field: 0.55,
  selector: 0.65,
};

export const INNER_ZONE_ROWS = [
  ['upper-in', 'upper-middle', 'upper-away'],
  ['middle-in', 'heart', 'middle-away'],
  ['lower-in', 'lower-middle', 'lower-away'],
] as const;

const CORNER_QUADRANT_DEFS: ReadonlyArray<{
  id: CornerQuadrantId;
  vertical: 'chase-high' | 'chase-low';
  horizontal: 'chase-in' | 'chase-away';
}> = [
  { id: 'top-left', vertical: 'chase-high', horizontal: 'chase-in' },
  { id: 'top-right', vertical: 'chase-high', horizontal: 'chase-away' },
  { id: 'bottom-left', vertical: 'chase-low', horizontal: 'chase-in' },
  { id: 'bottom-right', vertical: 'chase-low', horizontal: 'chase-away' },
];

export interface InnerZoneHeatCell {
  zoneId: string;
  xwoba: number;
}

export interface CornerQuadrantHeat {
  id: CornerQuadrantId;
  xwoba: number;
  zones: [string, string];
}

export interface OuterLZoneBounds {
  outerWidth: number;
  outerHeight: number;
  innerLeft: number;
  innerTop: number;
  innerRight: number;
  innerBottom: number;
}

export function buildOuterLZonePolygons(
  bounds: OuterLZoneBounds,
): Record<CornerQuadrantId, string> {
  const { outerWidth, outerHeight, innerLeft, innerTop, innerRight, innerBottom } = bounds;
  const midX = (innerLeft + innerRight) / 2;
  const midY = (innerTop + innerBottom) / 2;
  const toPoints = (points: Array<[number, number]>) =>
    points.map(([x, y]) => `${x},${y}`).join(' ');

  return {
    'top-left': toPoints([
      [0, 0],
      [midX, 0],
      [midX, innerTop],
      [innerLeft, innerTop],
      [innerLeft, midY],
      [0, midY],
    ]),
    'top-right': toPoints([
      [midX, 0],
      [outerWidth, 0],
      [outerWidth, midY],
      [innerRight, midY],
      [innerRight, innerTop],
      [midX, innerTop],
    ]),
    'bottom-left': toPoints([
      [0, midY],
      [innerLeft, midY],
      [innerLeft, innerBottom],
      [midX, innerBottom],
      [midX, outerHeight],
      [0, outerHeight],
    ]),
    'bottom-right': toPoints([
      [innerRight, midY],
      [outerWidth, midY],
      [outerWidth, outerHeight],
      [midX, outerHeight],
      [midX, innerBottom],
      [innerRight, innerBottom],
    ]),
  };
}

export function getZoneXwoba(
  zoneXwoba: Record<string, number> | null | undefined,
  zoneId: string,
): number {
  const value = zoneXwoba?.[zoneId];
  return typeof value === 'number' && Number.isFinite(value) ? value : DEFAULT_ZONE_XWOBA;
}

/**
 * Diverging MLB xwOBA heatmap color scale centered on the league-average
 * neutral band [0.310, 0.320]. Cold zones ramp blue down to 0.200; hot zones
 * ramp red up to 0.480.
 */
export function resolveZoneHeatColor(
  xwoba: number,
  variant: ZoneHeatVariant = 'selector',
): string {
  if (typeof xwoba !== 'number' || !Number.isFinite(xwoba)) {
    return 'transparent';
  }
  if (xwoba >= XWOBA_NEUTRAL_LOW && xwoba <= XWOBA_NEUTRAL_HIGH) {
    return 'transparent';
  }

  const maxAlpha = MAX_HEAT_ALPHA[variant];
  if (xwoba < XWOBA_NEUTRAL_LOW) {
    const t = Math.min(
      1,
      Math.max(0, (XWOBA_NEUTRAL_LOW - xwoba) / (XWOBA_NEUTRAL_LOW - XWOBA_COLD_CLAMP)),
    );
    const alpha = Number((t * maxAlpha).toFixed(3));
    return `rgba(37, 99, 235, ${alpha})`;
  }

  const t = Math.min(
    1,
    Math.max(0, (xwoba - XWOBA_NEUTRAL_HIGH) / (XWOBA_HOT_CLAMP - XWOBA_NEUTRAL_HIGH)),
  );
  const alpha = Number((t * maxAlpha).toFixed(3));
  return `rgba(220, 38, 38, ${alpha})`;
}

export function mirrorZoneIdForSide(zoneId: string, batterSide: BatterHeatSide): string {
  if (batterSide !== 'L') return zoneId;
  if (zoneId.endsWith('-in')) return `${zoneId.slice(0, -2)}away`;
  if (zoneId.endsWith('-away')) return `${zoneId.slice(0, -4)}in`;
  return zoneId;
}

export function mirrorChaseHorizontalForSide(
  horizontal: 'chase-in' | 'chase-away',
  batterSide: BatterHeatSide,
): 'chase-in' | 'chase-away' {
  if (batterSide !== 'L') return horizontal;
  return horizontal === 'chase-in' ? 'chase-away' : 'chase-in';
}

/**
 * Resolves the visual 3x3 heat grid for the batter's effective side.
 * Zones are batter-relative ("in" is toward the batter), so a left-handed
 * batter mirrors the in/away columns horizontally.
 */
export function resolveInnerZoneHeat(
  zoneXwoba: Record<string, number> | null | undefined,
  batterSide: BatterHeatSide = 'R',
): InnerZoneHeatCell[][] {
  return INNER_ZONE_ROWS.map((row) =>
    row.map((visualZoneId) => {
      const zoneId = mirrorZoneIdForSide(visualZoneId, batterSide);
      return { zoneId, xwoba: getZoneXwoba(zoneXwoba, zoneId) };
    }),
  );
}

/**
 * Resolves the four surrounding corner quadrants. Each quadrant blends the
 * vertical and horizontal chase-zone xwOBA values adjacent to it, mirroring the
 * horizontal chase side for left-handed batters.
 */
export function resolveCornerQuadrantHeat(
  zoneXwoba: Record<string, number> | null | undefined,
  batterSide: BatterHeatSide = 'R',
): CornerQuadrantHeat[] {
  return CORNER_QUADRANT_DEFS.map(({ id, vertical, horizontal }) => {
    const mirroredHorizontal = mirrorChaseHorizontalForSide(horizontal, batterSide);
    const xwoba = Math.round(
      ((getZoneXwoba(zoneXwoba, vertical) + getZoneXwoba(zoneXwoba, mirroredHorizontal)) / 2) * 1000,
    ) / 1000;
    return {
      id,
      xwoba,
      zones: [vertical, mirroredHorizontal],
    };
  });
}
