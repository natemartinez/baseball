import type { PitcherInfo, TimingTier } from '../../types/api';
import { computeBaselineEffectiveness } from '../../services/effectivenessModel';
import { evaluateChargingTiming } from '../../services/gamedayMath';

export const PITCH_TIMING_TARGET_MS = 1000;
export const PITCH_TIMING_MAX_HOLD_MS = 1500;
export const PITCH_TIMING_OUTCOME_HOLD_MS = 750;

export interface PitchTimingOutcome {
  timingTier: TimingTier;
  timingLabel: string;
  color: string;
}

const TIMING_OUTCOME_COLORS: Record<TimingTier, string> = {
  PERFECT: '#00E5FF',
  GOOD: '#10B981',
  OKAY: '#F59E0B',
  POOR: '#EF4444',
};

export function resolvePitchTimingOutcome(
  holdMs: number,
  effectiveness?: number,
): PitchTimingOutcome {
  const result = evaluateChargingTiming(
    Number.isFinite(holdMs) ? Math.max(0, holdMs) : 0,
    PITCH_TIMING_TARGET_MS,
    effectiveness,
  );
  return {
    timingTier: result.timingTier,
    timingLabel: result.timingLabel,
    color: TIMING_OUTCOME_COLORS[result.timingTier],
  };
}

export interface PitchTimingFeedback {
  color: string;
  hint: string;
  buttonText: string;
  isReleaseNow: boolean;
}

export function getPitchTimingFeedback(chargeRatio: number): PitchTimingFeedback {
  if (chargeRatio < 0.65) {
    return {
      color: '#EF4444',
      hint: 'EARLY • POOR',
      buttonText: 'CHARGING...',
      isReleaseNow: false,
    };
  }
  if (chargeRatio < 0.85) {
    return {
      color: '#F59E0B',
      hint: 'EARLY • OKAY',
      buttonText: 'CHARGING...',
      isReleaseNow: false,
    };
  }
  if (chargeRatio < 0.95) {
    return {
      color: '#10B981',
      hint: 'EARLY • GOOD',
      buttonText: 'CHARGING...',
      isReleaseNow: false,
    };
  }
  if (chargeRatio <= 1.05) {
    return {
      color: '#00E5FF',
      hint: 'PERFECT!',
      buttonText: 'RELEASE NOW!',
      isReleaseNow: true,
    };
  }
  if (chargeRatio <= 1.15) {
    return {
      color: '#10B981',
      hint: 'LATE • GOOD',
      buttonText: 'CHARGING...',
      isReleaseNow: false,
    };
  }
  if (chargeRatio <= 1.35) {
    return {
      color: '#F59E0B',
      hint: 'LATE • OKAY',
      buttonText: 'CHARGING...',
      isReleaseNow: false,
    };
  }
  return {
    color: '#EF4444',
    hint: 'LATE • POOR',
    buttonText: 'CHARGING...',
    isReleaseNow: false,
  };
}

export interface PitchTimingArc {
  rho: number;
  sweepAngle: number;
  arcD: string;
}

export function buildPitchTimingArc(
  cx: number,
  cy: number,
  rx: number,
  ry: number,
  chargingProgress: number | null | undefined,
): PitchTimingArc {
  const rho = Math.max(0, Math.min(chargingProgress ?? 0, 1.5));
  const fraction = Math.min(rho, 1.0);
  const sweepAngle = Math.min(0.9999, fraction) * 2 * Math.PI;
  if (sweepAngle <= 0.01) {
    return { rho, sweepAngle: 0, arcD: '' };
  }
  const round = (value: number) => Number(value.toFixed(4));
  const x0 = round(cx);
  const y0 = round(cy - ry);
  const x1 = round(cx + rx * Math.sin(sweepAngle));
  const y1 = round(cy - ry * Math.cos(sweepAngle));
  const largeArcFlag = sweepAngle > Math.PI ? 1 : 0;
  return {
    rho,
    sweepAngle,
    arcD: `M ${x0} ${y0} A ${rx} ${ry} 0 ${largeArcFlag} 1 ${x1} ${y1}`,
  };
}

export function resolveSelectedPitchEffectiveness(
  pitcher: PitcherInfo | null | undefined,
  selectedPitchName: string | null | undefined,
  pitchEffectiveness?: Record<string, number> | null,
): number {
  if (
    selectedPitchName &&
    pitchEffectiveness?.[selectedPitchName] != null
  ) {
    return pitchEffectiveness[selectedPitchName];
  }
  const selectedPitchItem = (pitcher?.arsenal ?? []).find(
    (pitch) => pitch.name === selectedPitchName,
  );
  if (selectedPitchItem) {
    return computeBaselineEffectiveness(
      selectedPitchItem.velocity_mph ?? 93,
      selectedPitchItem.break_rating ?? 75,
      selectedPitchItem.spin_rpm ?? 2400,
      selectedPitchItem.control_rating ?? 75,
    );
  }
  return 80.0;
}
