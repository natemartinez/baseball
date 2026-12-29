import type { BattedBallTelemetry } from '../types/api';
import type { PitchPhase } from '../store/gameStore';

/**
 * Validates a batted-ball trajectory payload.
 *
 * A trace is playable when it has a finite hang time and 3D/4D samples
 * (e.g., [x, y, z] for fielded grounders or [x, y, z, t] for aerodynamic ball flight).
 */
export function isValidBattedBallTrace(trace: unknown): trace is BattedBallTelemetry {
  if (!trace || typeof trace !== 'object') return false;
  const candidate = trace as Partial<BattedBallTelemetry>;
  if (!Number.isFinite(candidate.hang_time_s)) return false;

  const samples = candidate.samples;
  if (!Array.isArray(samples) || samples.length < 2) return false;

  let prevTimestamp: number | null = null;
  const samplesValid = samples.every((sample) => {
    if (
      !Array.isArray(sample) ||
      (sample.length !== 3 && sample.length !== 4) ||
      !sample.every((value) => Number.isFinite(value))
    ) {
      return false;
    }
    if (sample.length === 4 && typeof sample[3] === 'number') {
      if (prevTimestamp !== null && sample[3] < prevTimestamp) {
        return false;
      }
      prevTimestamp = sample[3];
    }
    return true;
  });
  if (!samplesValid) return false;

  if (candidate.events != null) {
    if (!Array.isArray(candidate.events)) return false;
    const eventsValid = candidate.events.every(
      (evt) =>
        evt &&
        typeof evt === 'object' &&
        typeof evt.t === 'number' &&
        Number.isFinite(evt.t) &&
        typeof evt.type === 'string' &&
        evt.type.length > 0 &&
        Array.isArray(evt.p) &&
        evt.p.length === 3 &&
        evt.p.every((coord) => typeof coord === 'number' && Number.isFinite(coord)),
    );
    if (!eventsValid) return false;
  }

  return true;
}

export interface BattedBallDisplayInput {
  pitchPhase: PitchPhase;
  latestTrace?: unknown;
}

/**
 * Chooses the batted-ball telemetry shown in the HUD. Metrics are only shown
 * after the resolved outcome is published (IDLE) and persist with the latest
 * pitch until the next pitch starts.
 */
export function resolveBattedBallTelemetryForDisplay({
  pitchPhase,
  latestTrace,
}: BattedBallDisplayInput): BattedBallTelemetry | null {
  if (pitchPhase !== 'IDLE') return null;
  return isValidBattedBallTrace(latestTrace) ? latestTrace : null;
}
