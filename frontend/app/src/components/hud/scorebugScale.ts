/** Desktop breakpoint and scale multipliers for the broadcast scorebug. */
export const SCOREBUG_DESKTOP_RAISE_SCALE = 1.33;
export const SCOREBUG_DESKTOP_REDUCE_FACTOR = 0.85;
export const SCOREBUG_DESKTOP_SCALE =
  SCOREBUG_DESKTOP_RAISE_SCALE * SCOREBUG_DESKTOP_REDUCE_FACTOR;
export const SCOREBUG_DESKTOP_MIN_WIDTH = 768;

export function isDesktopScorebug(platformOS: string, viewportWidth: number): boolean {
  return platformOS === 'web' && viewportWidth >= SCOREBUG_DESKTOP_MIN_WIDTH;
}

export function scorebugScaledSize(
  width: number,
  height: number,
  scale: number = SCOREBUG_DESKTOP_SCALE,
): { width: number; height: number } {
  return {
    width: Math.round(width * scale),
    height: Math.round(height * scale),
  };
}
