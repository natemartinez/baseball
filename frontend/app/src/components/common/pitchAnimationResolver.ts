import type { PitchAnimation } from '../../types/api';

export interface PitchAnimationSource {
  animation?: PitchAnimation | null;
  spin_axis_deg?: number | null;
  spinAxisDeg?: number | null;
  spin_rate_rpm?: number | null;
  spinRateRpm?: number | null;
  spin_rpm?: number | null;
  avg_spin_rpm?: number | null;
  horizontal_break_in?: number | null;
  horizontalBreakInches?: number | null;
  induced_vertical_break_in?: number | null;
  inducedVerticalBreakInches?: number | null;
  category?: string | null;
}

const DEFAULT_RPM = 2400;

function finite(value: unknown): number | null {
  if (value == null || typeof value === 'boolean') return null;
  const num = Number(value);
  return Number.isFinite(num) ? num : null;
}

function normalizeAxisDeg(deg: number): number {
  const wrapped = ((deg % 360) + 360) % 360;
  return Object.is(wrapped, -0) ? 0 : wrapped;
}

function categoryDefaultAxis(category: unknown): number {
  const normalized = String(category ?? '').trim().toLowerCase().replace(/[-\s]/g, '_');
  if (normalized.includes('break')) return 0;
  return 180;
}

function buildAnimation(axisDeg: number, rpm: number): PitchAnimation {
  const angle = normalizeAxisDeg(axisDeg);
  const radians = (angle * Math.PI) / 180;
  const rate = Math.max(0, rpm);
  return {
    spin_axis_deg: Number(angle.toFixed(4)),
    spin_axis: [
      Number(Math.cos(radians).toFixed(6)),
      Number(Math.sin(radians).toFixed(6)),
      0,
    ],
    spin_rate_rpm: rate,
    angular_velocity_rad_s: Number(((rate * 2 * Math.PI) / 60).toFixed(6)),
  };
}

/**
 * Resolves the authoritative backend `animation` property, with a physical-field
 * fallback for legacy or stale payloads that predate the animation contract.
 * Never branches on pitch names.
 */
export function resolvePitchAnimation(
  source: PitchAnimationSource | null | undefined,
): PitchAnimation | null {
  if (!source) return null;

  const embedded = source.animation;
  if (embedded && typeof embedded === 'object') {
    const embeddedDeg = finite(embedded.spin_axis_deg);
    const embeddedRpm = finite(embedded.spin_rate_rpm);
    if (embeddedDeg != null && embeddedRpm != null) {
      return buildAnimation(embeddedDeg, embeddedRpm);
    }
  }

  const rawAxis =
    finite(embedded?.spin_axis_deg) ??
    finite(source.spin_axis_deg) ??
    finite(source.spinAxisDeg);
  const rawRate =
    finite(embedded?.spin_rate_rpm) ??
    finite(source.spin_rpm) ??
    finite(source.spin_rate_rpm) ??
    finite(source.spinRateRpm) ??
    finite(source.avg_spin_rpm);

  const hb = finite(source.horizontal_break_in) ?? finite(source.horizontalBreakInches);
  const ivb =
    finite(source.induced_vertical_break_in) ??
    finite(source.inducedVerticalBreakInches);

  const hasPhysicalData =
    rawAxis != null || rawRate != null || hb != null || ivb != null;
  if (!hasPhysicalData) return null;

  let axisDeg = rawAxis;
  if (axisDeg == null && hb != null && ivb != null && Math.hypot(hb, ivb) > 1e-6) {
    axisDeg = normalizeAxisDeg((Math.atan2(ivb, hb) * 180) / Math.PI + 90);
  }
  if (axisDeg == null) {
    axisDeg = categoryDefaultAxis(source.category);
  }
  return buildAnimation(axisDeg, rawRate ?? DEFAULT_RPM);
}
