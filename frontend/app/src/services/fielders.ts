/**
 * Defensive fielder positions and baseline responsibility radii.
 *
 * Units are Statcast feet: +x is the right-field/first-base side, +y is depth
 * toward center field. The responsibility radius represents the area/zone
 * that each fielder is responsible for fielding. Keep in sync with
 * backend/engine/batting_engine/contact_outcome.py FIELDERS.
 */
export interface Fielder {
  id: string;
  label: string;
  name: string;
  x: number;
  y: number;
  responsibility_radius: number;
}

export interface FielderReach extends Fielder {
  distance: number;
}

export const FIELDERS: Fielder[] = [
  { id: 'C', label: 'C', name: 'catcher', x: 0, y: -2.5, responsibility_radius: 26 },
  { id: 'P', label: 'P', name: 'pitcher', x: 0, y: 60.5, responsibility_radius: 26 },
  { id: '1B', label: '1B', name: 'first base', x: 63.3, y: 81.0, responsibility_radius: 44 },
  { id: '2B', label: '2B', name: 'second base', x: 45, y: 115, responsibility_radius: 48 },
  { id: 'SS', label: 'SS', name: 'shortstop', x: -45, y: 115, responsibility_radius: 48 },
  { id: '3B', label: '3B', name: 'third base', x: -60.5, y: 78.1, responsibility_radius: 44 },
  { id: 'LF', label: 'LF', name: 'left field', x: -122, y: 268, responsibility_radius: 64 },
  { id: 'CF', label: 'CF', name: 'center field', x: 0, y: 335, responsibility_radius: 68 },
  { id: 'RF', label: 'RF', name: 'right field', x: 122, y: 268, responsibility_radius: 64 },
];

/** Nearest fielder whose responsibility radius contains the landing point. */
export function fielderResponsibleFor(
  landingX: number,
  landingY: number,
): FielderReach | null {
  let nearest: FielderReach | null = null;
  for (const fielder of FIELDERS) {
    const distance = Math.hypot(landingX - fielder.x, landingY - fielder.y);
    if (distance <= fielder.responsibility_radius && (nearest === null || distance < nearest.distance)) {
      nearest = { ...fielder, distance };
    }
  }
  return nearest;
}

/** Backward-compatible alias for fielderResponsibleFor. */
export const fielderForLanding = fielderResponsibleFor;

export interface FieldingZoneDef {
  id: 'C' | 'P' | '1B' | '2B' | 'SS' | '3B' | 'LF' | 'CF' | 'RF';
  xMin: number | null;
  xMax: number | null;
  yMin: number | null;
  yMax: number | null;
  angleMinDeg?: number | null;
  angleMaxDeg?: number | null;
  color: string;
}

/**
 * Authoritative Statcast Fielding Responsibility Map (1 unit = 1 ft).
 * Keep in sync with backend/engine/game_engine/fielding_logic/zones.py.
 */
export const FIELDING_ZONES: FieldingZoneDef[] = [
  { id: 'C', xMin: -40, xMax: 40, yMin: -30, yMax: 50, angleMinDeg: null, angleMaxDeg: null, color: '#a855f7' },
  { id: 'P', xMin: -15, xMax: 15, yMin: 25, yMax: 80, angleMinDeg: null, angleMaxDeg: null, color: '#f59e0b' },
  { id: '1B', xMin: 15, xMax: 90, yMin: 35, yMax: 120, angleMinDeg: null, angleMaxDeg: null, color: '#f97316' },
  { id: '2B', xMin: 0, xMax: 65, yMin: 65, yMax: 155, angleMinDeg: null, angleMaxDeg: null, color: '#22c55e' },
  { id: 'SS', xMin: -65, xMax: 0, yMin: 65, yMax: 155, angleMinDeg: null, angleMaxDeg: null, color: '#3b82f6' },
  { id: '3B', xMin: -90, xMax: -15, yMin: 35, yMax: 120, angleMinDeg: null, angleMaxDeg: null, color: '#ef4444' },
  { id: 'LF', xMin: null, xMax: -40, yMin: 115, yMax: null, angleMinDeg: null, angleMaxDeg: -15, color: '#8b5cf6' },
  { id: 'CF', xMin: null, xMax: null, yMin: 145, yMax: null, angleMinDeg: -22.5, angleMaxDeg: 22.5, color: '#14b8a6' },
  { id: 'RF', xMin: 40, xMax: null, yMin: 115, yMax: null, angleMinDeg: 15, angleMaxDeg: null, color: '#84cc16' },
];

/**
 * Returns true when Statcast point `(x, y)` falls inside `zone` (expanded by `marginFt`),
 * mirroring `FieldingZone.contains` in `zones.py`.
 */
export function isPointInFieldingZone(
  zone: FieldingZoneDef,
  x: number,
  y: number,
  marginFt = 0,
): boolean {
  const m = Math.max(0.0, marginFt);
  if (zone.xMin !== null && x < zone.xMin - m) return false;
  if (zone.xMax !== null && x > zone.xMax + m) return false;
  if (zone.yMin !== null && y < zone.yMin - m) return false;
  if (zone.yMax !== null && y > zone.yMax + m) return false;

  const angleMinDeg = zone.angleMinDeg ?? null;
  const angleMaxDeg = zone.angleMaxDeg ?? null;
  if (angleMinDeg !== null || angleMaxDeg !== null) {
    if (y <= 0.0) return false;
    const r = Math.hypot(x, y);
    const phiDeg = r > 1e-6 ? (Math.atan2(x, y) * 180) / Math.PI : 0.0;
    const angleSlackDeg =
      m > 0.0 ? (Math.atan2(m, Math.max(1.0, r)) * 180) / Math.PI : 0.0;
    if (angleMinDeg !== null && phiDeg < angleMinDeg - angleSlackDeg) {
      return false;
    }
    if (angleMaxDeg !== null && phiDeg > angleMaxDeg + angleSlackDeg) {
      return false;
    }
  }

  return true;
}

type Point2D = [number, number];

function clipPolygonHalfPlane(
  polygon: Point2D[],
  isInside: (p: Point2D) => boolean,
  intersect: (a: Point2D, b: Point2D) => Point2D,
): Point2D[] {
  if (polygon.length === 0) return [];
  const out: Point2D[] = [];
  for (let i = 0; i < polygon.length; i++) {
    const curr = polygon[i];
    const prev = polygon[(i + polygon.length - 1) % polygon.length];
    const currIn = isInside(curr);
    const prevIn = isInside(prev);
    if (currIn !== prevIn) {
      out.push(intersect(prev, curr));
    }
    if (currIn) {
      out.push(curr);
    }
  }
  return out;
}

function dedupePolygonVertices(polygon: Point2D[]): Point2D[] {
  const deduped: Point2D[] = [];
  for (const pt of polygon) {
    const prev = deduped[deduped.length - 1];
    if (!prev || Math.hypot(pt[0] - prev[0], pt[1] - prev[1]) > 1e-6) {
      deduped.push(pt);
    }
  }
  if (deduped.length > 1) {
    const first = deduped[0];
    const last = deduped[deduped.length - 1];
    if (Math.hypot(first[0] - last[0], first[1] - last[1]) <= 1e-6) {
      deduped.pop();
    }
  }
  return deduped;
}

/**
 * Builds a closed Statcast `[x, y]` polygon for `zone` (4 exact box vertices for
 * infield zones; curved wedge clipped to `maxRadiusFt` for angular outfield zones).
 */
export function buildZonePolygonStatcast(
  zone: FieldingZoneDef,
  maxRadiusFt = 420,
): [number, number][] {
  const angleMinDeg = zone.angleMinDeg ?? null;
  const angleMaxDeg = zone.angleMaxDeg ?? null;

  if (angleMinDeg === null && angleMaxDeg === null) {
    const x0 = zone.xMin !== null ? zone.xMin : -maxRadiusFt;
    const x1 = zone.xMax !== null ? zone.xMax : maxRadiusFt;
    const y0 = zone.yMin !== null ? zone.yMin : -30;
    const y1 = zone.yMax !== null ? zone.yMax : maxRadiusFt;
    if (x0 >= x1 || y0 >= y1) return [];
    return [
      [x0, y0],
      [x1, y0],
      [x1, y1],
      [x0, y1],
    ];
  }

  const r = Math.max(0, maxRadiusFt);
  if (r <= 0) return [];
  const phiMin = angleMinDeg !== null ? angleMinDeg : -90;
  const phiMax = angleMaxDeg !== null ? angleMaxDeg : 90;
  if (phiMin >= phiMax) return [];

  const steps = Math.max(8, Math.ceil((phiMax - phiMin) / 2));
  let poly: Point2D[] = [[0, 0]];
  for (let i = 0; i <= steps; i++) {
    const phiRad = ((phiMin + (phiMax - phiMin) * (i / steps)) * Math.PI) / 180;
    poly.push([r * Math.sin(phiRad), r * Math.cos(phiRad)]);
  }

  const clipAxis = (
    axis: 0 | 1,
    bound: number,
    keepGreater: boolean,
  ): void => {
    poly = clipPolygonHalfPlane(
      poly,
      (p) => (keepGreater ? p[axis] >= bound : p[axis] <= bound),
      (a, b) => {
        const denom = b[axis] - a[axis];
        const t = Math.abs(denom) > 1e-12 ? (bound - a[axis]) / denom : 0;
        const other = axis === 0 ? 1 : 0;
        const otherVal = a[other] + t * (b[other] - a[other]);
        return axis === 0 ? [bound, otherVal] : [otherVal, bound];
      },
    );
  };

  if (zone.xMin !== null) clipAxis(0, zone.xMin, true);
  if (zone.xMax !== null) clipAxis(0, zone.xMax, false);
  if (zone.yMin !== null) clipAxis(1, zone.yMin, true);
  if (zone.yMax !== null) clipAxis(1, zone.yMax, false);

  const cleaned = dedupePolygonVertices(poly);
  return cleaned.length >= 3 ? cleaned : [];
}
