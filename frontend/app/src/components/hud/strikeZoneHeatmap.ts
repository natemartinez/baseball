export type ZoneHeatVariant = 'selector' | 'field';
export type BatterHeatSide = 'L' | 'R';
export type CornerQuadrantId = 'top-left' | 'top-right' | 'bottom-left' | 'bottom-right';

export const DEFAULT_ZONE_SLG = 0.35;

const INNER_ZONE_ROWS = [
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
  slg: number;
}

export interface CornerQuadrantHeat {
  id: CornerQuadrantId;
  slg: number;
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

export function getZoneSlg(
  hotZones: Record<string, number> | null | undefined,
  zoneId: string,
): number {
  const value = hotZones?.[zoneId];
  return typeof value === 'number' && Number.isFinite(value) ? value : DEFAULT_ZONE_SLG;
}

export function resolveZoneHeatColor(
  slg: number,
  variant: ZoneHeatVariant = 'selector',
): string {
  const value = Number.isFinite(slg) ? slg : DEFAULT_ZONE_SLG;
  if (variant === 'field') {
    if (value >= 0.8) return 'rgba(220, 38, 38, 0.42)';
    if (value >= 0.6) return 'rgba(249, 115, 22, 0.36)';
    if (value >= 0.45) return 'rgba(245, 158, 11, 0.24)';
    if (value >= 0.3) return 'rgba(56, 189, 248, 0.22)';
    return 'rgba(37, 99, 235, 0.34)';
  }
  if (value >= 0.8) return 'rgba(183, 28, 28, 0.65)';
  if (value >= 0.6) return 'rgba(191, 54, 12, 0.62)';
  if (value >= 0.45) return 'rgba(255, 143, 0, 0.5)';
  if (value >= 0.3) return 'rgba(56, 189, 248, 0.3)';
  return 'rgba(37, 99, 235, 0.42)';
}

function mirrorZoneIdForSide(zoneId: string, batterSide: BatterHeatSide): string {
  if (batterSide !== 'L') return zoneId;
  if (zoneId.endsWith('-in')) return `${zoneId.slice(0, -2)}away`;
  if (zoneId.endsWith('-away')) return `${zoneId.slice(0, -4)}in`;
  return zoneId;
}

function mirrorChaseHorizontalForSide(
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
  hotZones: Record<string, number> | null | undefined,
  batterSide: BatterHeatSide = 'R',
): InnerZoneHeatCell[][] {
  return INNER_ZONE_ROWS.map((row) =>
    row.map((visualZoneId) => {
      const zoneId = mirrorZoneIdForSide(visualZoneId, batterSide);
      return { zoneId, slg: getZoneSlg(hotZones, zoneId) };
    }),
  );
}

/**
 * Resolves the four surrounding corner quadrants. Each quadrant blends the
 * vertical and horizontal chase-zone SLG values adjacent to it, mirroring the
 * horizontal chase side for left-handed batters.
 */
export function resolveCornerQuadrantHeat(
  hotZones: Record<string, number> | null | undefined,
  batterSide: BatterHeatSide = 'R',
): CornerQuadrantHeat[] {
  return CORNER_QUADRANT_DEFS.map(({ id, vertical, horizontal }) => {
    const mirroredHorizontal = mirrorChaseHorizontalForSide(horizontal, batterSide);
    const slg = Math.round(
      ((getZoneSlg(hotZones, vertical) + getZoneSlg(hotZones, mirroredHorizontal)) / 2) * 1000,
    ) / 1000;
    return {
      id,
      slg,
      zones: [vertical, mirroredHorizontal],
    };
  });
}
