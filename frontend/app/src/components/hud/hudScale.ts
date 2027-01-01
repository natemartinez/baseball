export const HUD_REF_WIDTH = 1920;
export const HUD_REF_HEIGHT = 1080;
export const HUD_MIN_SCALE = 1;
export const HUD_MAX_SCALE = 2;

/**
 * Computes a uniform scale multiplier for fixed-pixel HUD chrome so buttons,
 * scorebug, pitch selector, and player info bars stay proportional to the
 * 3D viewport on 1440p/4K/ultrawide screens without oversizing on 1080p or
 * shrinking on mobile.
 */
export function computeHudScale(screenWidth: number, screenHeight: number): number {
  if (
    typeof screenWidth !== 'number' ||
    typeof screenHeight !== 'number' ||
    !Number.isFinite(screenWidth) ||
    !Number.isFinite(screenHeight) ||
    screenWidth <= 0 ||
    screenHeight <= 0
  ) {
    return HUD_MIN_SCALE;
  }
  const raw = Math.min(screenWidth / HUD_REF_WIDTH, screenHeight / HUD_REF_HEIGHT);
  return Math.max(HUD_MIN_SCALE, Math.min(HUD_MAX_SCALE, raw));
}
