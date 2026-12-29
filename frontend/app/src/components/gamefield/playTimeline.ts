import { sampleBattedBallTrajectory } from './battedBallTrajectory';
import type {
  BattedBallSample,
  BattedBallTelemetry,
  ThrowTelemetry,
  TrajectoryEvent,
} from '../../types/api';

export const DEFAULT_SETTLE_WINDOW_S = 2.5;

export const STATCAST_BASE_TARGETS: Record<string, [number, number, number]> = {
  HOME: [0, 0, 0],
  '1B': [63.64, 63.64, 3],
  '2B': [0, 127.28, 3],
  '3B': [-63.64, 63.64, 3],
};

function finiteOrNull(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

function toStatcastSample(sample: BattedBallSample): [number, number, number] {
  return [
    Number.isFinite(sample[0]) ? sample[0] : 0,
    Number.isFinite(sample[1]) ? sample[1] : 0,
    Number.isFinite(sample[2]) ? sample[2] : 0,
  ];
}

function sampleThrowAtTime(
  samples: BattedBallSample[],
  elapsed: number,
  duration: number,
): [number, number, number] {
  return sampleBattedBallTrajectory(samples, elapsed, duration).pos;
}

export function resolveThrowStartTime(throwTech: ThrowTelemetry): number {
  const samples = throwTech.samples;
  const sampleStart =
    Array.isArray(samples) && samples.length > 0
      ? finiteOrNull(samples[0][3])
      : null;
  return sampleStart ?? finiteOrNull(throwTech.throw_start_time_s) ?? 0;
}

export function resolveThrowEndTime(throwTech: ThrowTelemetry): number {
  const samples = throwTech.samples;
  const sampleEnd =
    Array.isArray(samples) && samples.length > 0
      ? finiteOrNull(samples[samples.length - 1][3])
      : null;
  return sampleEnd ?? finiteOrNull(throwTech.ball_arrival_time_s) ?? resolveThrowStartTime(throwTech);
}

export function resolveThrowTargetPoint(
  throwTech: ThrowTelemetry,
): [number, number, number] | null {
  const point = throwTech.target_point;
  if (Array.isArray(point) && point.length >= 2) {
    const x = finiteOrNull(point[0]);
    const y = finiteOrNull(point[1]);
    if (x !== null && y !== null) {
      return [x, y, finiteOrNull(point[2]) ?? 3];
    }
  }
  const base = String(throwTech.target_base ?? '').toUpperCase();
  return STATCAST_BASE_TARGETS[base] ?? null;
}

export function resolvePlayEndTime(
  trace: Pick<BattedBallTelemetry, 'hang_time_s' | 'play_end_time_s' | 'throws' | 'settle_window_s'>,
): number {
  const hangTime = Math.max(finiteOrNull(trace.hang_time_s) ?? 0.05, 0.05);
  const explicitEnd = finiteOrNull(trace.play_end_time_s);
  if (explicitEnd !== null && explicitEnd > hangTime) {
    return explicitEnd;
  }
  const throws = Array.isArray(trace.throws) ? trace.throws : [];
  if (throws.length > 0) {
    const lastArrival = Math.max(...throws.map(resolveThrowEndTime));
    if (Number.isFinite(lastArrival)) {
      const settle = finiteOrNull(trace.settle_window_s) ?? DEFAULT_SETTLE_WINDOW_S;
      return Math.max(hangTime, lastArrival + settle);
    }
  }
  return hangTime;
}

export interface PlayBallPositionInput {
  samples: readonly BattedBallSample[];
  hangTime: number;
  throws?: readonly ThrowTelemetry[] | null;
  events?: readonly TrajectoryEvent[] | null;
}

export function resolvePlayBallPosition(
  input: PlayBallPositionInput,
  elapsed: number,
): [number, number, number] {
  const samples = input.samples ?? [];
  const hangTime = Math.max(input.hangTime, 0.05);
  if (samples.length === 0) return [0, 0, 3];
  if (elapsed <= hangTime) {
    return sampleBattedBallTrajectory(samples, elapsed, hangTime, input.events).pos;
  }

  let lastPosition = toStatcastSample(samples[samples.length - 1]);
  const throws = [...(input.throws ?? [])].sort(
    (a, b) => resolveThrowStartTime(a) - resolveThrowStartTime(b),
  );
  for (const throwTech of throws) {
    const throwSamples = (throwTech.samples ?? []).filter(
      (sample): sample is BattedBallSample => Array.isArray(sample) && sample.length >= 3,
    );
    if (throwSamples.length === 0) continue;
    const startTime = resolveThrowStartTime(throwTech);
    const endTime = Math.max(resolveThrowEndTime(throwTech), startTime + 0.001);
    if (elapsed < startTime) {
      return lastPosition;
    }
    if (elapsed <= endTime + 1e-6) {
      return sampleThrowAtTime(throwSamples, elapsed, endTime);
    }
    lastPosition = toStatcastSample(throwSamples[throwSamples.length - 1]);
  }
  return lastPosition;
}

export interface FielderThrowTarget {
  target: [number, number, number];
  throwStartTime: number;
  arrivalTime: number;
}

export function resolveFielderThrowTarget(
  fielderId: string,
  throws: ThrowTelemetry[] | null | undefined,
): FielderThrowTarget | null {
  if (!Array.isArray(throws) || throws.length === 0) return null;
  const matching = throws
    .filter((throwTech) => String(throwTech.receiver_id ?? '').toUpperCase() === fielderId.toUpperCase())
    .sort((a, b) => resolveThrowStartTime(a) - resolveThrowStartTime(b));
  if (matching.length === 0) return null;
  const latest = matching[matching.length - 1];
  const target = resolveThrowTargetPoint(latest);
  if (!target) return null;
  return {
    target,
    throwStartTime: resolveThrowStartTime(latest),
    arrivalTime: resolveThrowEndTime(latest),
  };
}
