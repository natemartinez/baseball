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
  color: string;
}

/**
 * Authoritative Statcast Fielding Responsibility Map (1 unit = 1 ft).
 * Keep in sync with backend/engine/game_engine/fielding_logic/zones.py.
 */
export const FIELDING_ZONES: FieldingZoneDef[] = [
  { id: 'C', xMin: -40, xMax: 40, yMin: -30, yMax: 50, color: '#a855f7' },
  { id: 'P', xMin: -45, xMax: 45, yMin: 25, yMax: 110, color: '#f59e0b' },
  { id: '1B', xMin: 30, xMax: 90, yMin: 35, yMax: 120, color: '#f97316' },
  { id: '2B', xMin: 0, xMax: 65, yMin: 65, yMax: 155.5, color: '#22c55e' },
  { id: 'SS', xMin: -65, xMax: 0, yMin: 65, yMax: 155.5, color: '#3b82f6' },
  { id: '3B', xMin: -90, xMax: -30, yMin: 35, yMax: 120, color: '#ef4444' },
  { id: 'LF', xMin: null, xMax: -40, yMin: 115, yMax: null, color: '#8b5cf6' },
  { id: 'CF', xMin: -55, xMax: 55, yMin: 145, yMax: null, color: '#14b8a6' },
  { id: 'RF', xMin: 40, xMax: null, yMin: 115, yMax: null, color: '#84cc16' },
];
