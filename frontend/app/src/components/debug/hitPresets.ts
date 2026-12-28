import type { ActiveBattedBallData } from '../gamefield/types';
import {
  buildZonePolygonStatcast,
  type FieldingZoneDef,
} from '../../services/fielders';
import type {
  FieldingRolesTelemetry,
  PossessionTelemetry,
  ThrowTelemetry,
  TrajectoryEvent,
} from '../../types/api';

export interface HitPreset {
  id: string;
  name: string;
  category: 'grounder' | 'line_drive' | 'fly_ball' | 'home_run';
  description: string;
  launchAngle: number;
  exitVelocity: number;
  sprayAngle: number;
  hangTime: number;
  isGrounder: boolean;
  landingPos: [number, number, number];
  apexHeight: number;
  distance: number;
  samples: [number, number, number, number][];
  events?: TrajectoryEvent[] | null;
  backspinRpm?: number | null;
  sidespinRpm?: number | null;
  fielded?: boolean;
  fielderId?: string | null;
  fieldingType?: string | null;
  fielderStart?: [number, number] | null;
  interceptPoint?: [number, number, number] | null;
  fieldingRoles?: FieldingRolesTelemetry | null;
}

export const MAX_GROUND_DISTANCE_FT = 420.0;

function clamp(value: number, low: number, high: number): number {
  return Math.max(low, Math.min(high, value));
}

function roundTo(value: number, decimals: number): number {
  const factor = 10 ** decimals;
  return Math.round(value * factor) / factor;
}

/**
 * Calibrated offline fallback presets generated from backend `ball_flight.py` (Nathan 3D + wall solver).
 * Live debug launches always hit `/api/debug/hit` first and only use these presets when offline.
 */
export const HIT_PRESETS: HitPreset[] = [
  {
    id: 'ss_chopper',
    name: 'Chopper to Shortstop',
    category: 'grounder',
    description: 'Bouncing chopper toward shortstop. Tests 1B soft look-at weighting & turf bounce filtering.',
    launchAngle: -5.0,
    exitVelocity: 88.0,
    sprayAngle: -19.4,
    hangTime: 1.52,
    isGrounder: true,
    landingPos: [-41.4, 0, -117.4],
    apexHeight: 3.0,
    distance: 124.5,
    backspinRpm: -520.0,
    sidespinRpm: 0.0,
    events: [
      { t: 0.207, type: 'TOUCHDOWN', p: [-8.61, 24.46, 0.0] },
      { t: 0.566, type: 'BOUNCE', p: [-20.35, 57.78, 0.0] },
    ],
    samples: [
      [0.0, 0.0, 3.0, 0.0],
      [-2.68, 7.62, 2.22, 0.063],
      [-5.33, 15.13, 1.32, 0.127],
      [-7.93, 22.53, 0.29, 0.19],
      [-8.61, 24.46, 0.0, 0.207],
      [-10.18, 28.91, 0.24, 0.253],
      [-12.29, 34.89, 0.46, 0.317],
      [-14.37, 40.8, 0.54, 0.38],
      [-16.42, 46.64, 0.48, 0.443],
      [-18.46, 52.41, 0.29, 0.507],
      [-20.35, 57.78, 0.0, 0.566],
      [-20.44, 58.03, 0.0, 0.57],
      [-21.91, 62.22, 0.0, 0.633],
      [-23.38, 66.4, 0.0, 0.697],
      [-24.85, 70.58, 0.0, 0.76],
      [-26.33, 74.76, 0.0, 0.823],
      [-27.8, 78.94, 0.0, 0.887],
      [-29.27, 83.12, 0.0, 0.95],
      [-30.74, 87.3, 0.0, 1.013],
      [-32.13, 91.24, 0.0, 1.077],
      [-33.45, 94.98, 0.0, 1.14],
      [-34.77, 98.72, 0.0, 1.203],
      [-36.08, 102.46, 0.0, 1.267],
      [-37.4, 106.2, 0.0, 1.33],
      [-38.72, 109.94, 0.0, 1.393],
      [-40.03, 113.68, 0.0, 1.457],
      [-41.35, 117.42, 0.0, 1.52],
    ],
    fielded: true,
    fielderId: 'SS',
    fieldingType: 'GROUND_SCOOP',
    fielderStart: [-45.0, 115.0],
    interceptPoint: [-41.35, 117.42, 0.0],
  },
  {
    id: '1b_grounder',
    name: 'Sharp Grounder to 1B',
    category: 'grounder',
    description: 'Hard-hit ground ball hugging the first-base line.',
    launchAngle: 2.0,
    exitVelocity: 95.0,
    sprayAngle: 44.2,
    hangTime: 0.86,
    isGrounder: true,
    landingPos: [72.5, 0, -74.5],
    apexHeight: 3.4,
    distance: 104.0,
    backspinRpm: -65.0,
    sidespinRpm: 0.0,
    events: [{ t: 0.609, type: 'TOUCHDOWN', p: [54.97, 56.53, 0.0] }],
    samples: [
      [0.0, 0.0, 3.0, 0.0],
      [3.46, 3.56, 3.15, 0.036],
      [6.89, 7.09, 3.26, 0.072],
      [10.29, 10.59, 3.33, 0.107],
      [13.67, 14.05, 3.35, 0.143],
      [17.01, 17.49, 3.34, 0.179],
      [20.32, 20.89, 3.28, 0.215],
      [23.6, 24.27, 3.18, 0.251],
      [26.86, 27.62, 3.04, 0.287],
      [30.08, 30.94, 2.86, 0.323],
      [33.29, 34.23, 2.64, 0.358],
      [36.46, 37.49, 2.38, 0.394],
      [39.61, 40.73, 2.08, 0.43],
      [42.73, 43.94, 1.74, 0.466],
      [45.82, 47.12, 1.36, 0.502],
      [48.89, 50.28, 0.95, 0.537],
      [51.94, 53.41, 0.49, 0.573],
      [54.96, 56.52, 0.0, 0.609],
      [57.52, 59.14, 0.19, 0.645],
      [60.05, 61.75, 0.34, 0.681],
      [62.57, 64.34, 0.45, 0.717],
      [65.07, 66.92, 0.52, 0.752],
      [67.56, 69.47, 0.54, 0.788],
      [70.03, 72.01, 0.52, 0.824],
      [72.48, 74.54, 0.47, 0.86],
    ],
    fielded: true,
    fielderId: '1B',
    fieldingType: 'GROUND_SCOOP',
    fielderStart: [63.3, 81.0],
    interceptPoint: [72.48, 74.54, 0.0],
  },
  {
    id: 'line_drive_gap',
    name: 'Line Drive into Gap',
    category: 'line_drive',
    description: 'Searing line drive into the left-center alley caroming off the wall.',
    launchAngle: 16.0,
    exitVelocity: 104.0,
    sprayAngle: -16.0,
    hangTime: 5.425,
    isGrounder: false,
    landingPos: [-87.0, 0, -303.4],
    apexHeight: 30.8,
    distance: 392.0,
    backspinRpm: 1468.0,
    sidespinRpm: 0.0,
    events: [
      { t: 2.972, type: 'TOUCHDOWN', p: [-87.0, 303.4, 0.0] },
      { t: 3.796, type: 'BOUNCE', p: [-99.95, 348.55, 0.0] },
      { t: 4.065, type: 'BOUNCE', p: [-103.36, 360.45, 0.0] },
      { t: 4.713, type: 'WALL_HIT', p: [-108.89, 379.77, 0.0] },
    ],
    samples: [
      [0.0, 0.0, 3.0, 0.0],
      [-7.12, 24.82, 10.03, 0.181],
      [-13.88, 48.41, 15.96, 0.362],
      [-20.33, 70.89, 20.84, 0.542],
      [-26.49, 92.37, 24.71, 0.723],
      [-32.39, 112.95, 27.61, 0.904],
      [-38.05, 132.71, 29.57, 1.085],
      [-43.5, 151.72, 30.63, 1.266],
      [-48.76, 170.04, 30.8, 1.447],
      [-53.83, 187.73, 30.12, 1.627],
      [-58.74, 204.84, 28.6, 1.808],
      [-63.49, 221.41, 26.26, 1.989],
      [-68.1, 237.48, 23.11, 2.17],
      [-72.57, 253.07, 19.19, 2.351],
      [-76.91, 268.23, 14.5, 2.532],
      [-81.14, 282.96, 9.06, 2.712],
      [-85.25, 297.31, 2.89, 2.893],
      [-87.0, 303.4, 0.0, 2.972],
      [-88.67, 309.24, 1.15, 3.074],
      [-91.58, 319.37, 2.37, 3.255],
      [-94.43, 329.3, 2.57, 3.436],
      [-97.22, 339.04, 1.77, 3.617],
      [-99.95, 348.55, 0.0, 3.796],
      [-99.96, 348.6, 0.0, 3.797],
      [-102.27, 356.65, 0.25, 3.978],
      [-103.36, 360.45, 0.0, 4.065],
      [-104.23, 363.5, 0.0, 4.159],
      [-105.9, 369.33, 0.0, 4.34],
      [-107.38, 374.51, 0.0, 4.521],
      [-108.79, 379.45, 0.0, 4.702],
      [-108.89, 379.77, 0.0, 4.713],
      [-107.54, 378.84, 0.0, 4.883],
      [-106.5, 378.12, 0.0, 5.063],
      [-105.88, 377.69, 0.0, 5.244],
      [-105.67, 377.54, 0.0, 5.425],
    ],
    fielded: false,
    fielderId: 'LF',
    fieldingType: 'UNFIELDED',
    fielderStart: [-122.0, 268.0],
    interceptPoint: [-105.67, 377.54, 0.0],
  },
  {
    id: 'fly_ball_rf',
    name: 'Fly Ball to Right Field',
    category: 'fly_ball',
    description: 'Towering fly ball to RF. Tests elevation coupling, dynamic FOV zoom, and catch framing.',
    launchAngle: 32.0,
    exitVelocity: 90.0,
    sprayAngle: 24.0,
    hangTime: 4.62,
    isGrounder: false,
    landingPos: [137.4, 0, -308.6],
    apexHeight: 75.5,
    distance: 337.8,
    backspinRpm: 2236.0,
    sidespinRpm: 0.0,
    events: [],
    samples: [
      [0.0, 0.0, 3.0, 0.0],
      [6.85, 15.39, 13.31, 0.154],
      [13.4, 30.1, 22.71, 0.308],
      [19.68, 44.2, 31.25, 0.462],
      [25.71, 57.74, 38.96, 0.616],
      [31.51, 70.78, 45.87, 0.77],
      [37.11, 83.35, 52.0, 0.924],
      [42.52, 95.49, 57.39, 1.078],
      [47.75, 107.25, 62.03, 1.232],
      [52.82, 118.64, 65.97, 1.386],
      [57.75, 129.71, 69.21, 1.54],
      [62.54, 140.47, 71.77, 1.694],
      [67.21, 150.96, 73.65, 1.848],
      [71.76, 161.18, 74.88, 2.002],
      [76.21, 171.17, 75.47, 2.156],
      [80.56, 180.93, 75.42, 2.31],
      [84.81, 190.49, 74.74, 2.464],
      [88.98, 199.86, 73.45, 2.618],
      [93.08, 209.05, 71.55, 2.772],
      [97.09, 218.07, 69.06, 2.926],
      [101.04, 226.94, 65.98, 3.08],
      [104.92, 235.65, 62.31, 3.234],
      [108.74, 244.23, 58.09, 3.388],
      [112.5, 252.68, 53.3, 3.542],
      [116.2, 261.0, 47.96, 3.696],
      [119.86, 269.2, 42.09, 3.85],
      [123.46, 277.29, 35.69, 4.004],
      [127.01, 285.27, 28.78, 4.158],
      [130.52, 293.15, 21.36, 4.312],
      [133.98, 300.92, 13.45, 4.466],
      [137.4, 308.6, 5.0, 4.62],
    ],
    fielded: true,
    fielderId: 'RF',
    fieldingType: 'ROUTINE_FLY_CATCH',
    fielderStart: [122.0, 268.0],
    interceptPoint: [137.4, 308.6, 5.0],
  },
  {
    id: 'moonshot_hr',
    name: 'Moonshot Home Run',
    category: 'home_run',
    description: '430-ft blast clearing the 420-ft center-field wall.',
    launchAngle: 28.0,
    exitVelocity: 110.0,
    sprayAngle: 0.0,
    hangTime: 5.003,
    isGrounder: false,
    landingPos: [0.0, 0, -430.1],
    apexHeight: 84.3,
    distance: 430.1,
    backspinRpm: 2044.0,
    sidespinRpm: 0.0,
    events: [
      { t: 4.834, type: 'OVER_WALL_HR', p: [0.0, 420.0, 9.85] },
      { t: 5.003, type: 'TOUCHDOWN', p: [0.0, 430.07, 0.0] },
      { t: 5.003, type: 'REST', p: [0.0, 430.07, 0.0] },
    ],
    samples: [
      [0.0, 0.0, 3.0, 0.0],
      [0.0, 28.67, 17.87, 0.208],
      [0.0, 55.49, 30.98, 0.417],
      [0.0, 80.7, 42.46, 0.625],
      [0.0, 104.49, 52.4, 0.834],
      [0.0, 127.03, 60.88, 1.042],
      [0.0, 148.46, 67.97, 1.251],
      [0.0, 168.92, 73.73, 1.459],
      [0.0, 188.49, 78.2, 1.668],
      [0.0, 207.27, 81.43, 1.876],
      [0.0, 225.35, 83.45, 2.085],
      [0.0, 242.79, 84.29, 2.293],
      [0.0, 259.65, 83.99, 2.501],
      [0.0, 275.97, 82.56, 2.71],
      [0.0, 291.82, 80.05, 2.918],
      [0.0, 307.21, 76.46, 3.127],
      [0.0, 322.2, 71.82, 3.335],
      [0.0, 336.8, 66.17, 3.544],
      [0.0, 351.04, 59.51, 3.752],
      [0.0, 364.95, 51.87, 3.961],
      [0.0, 378.55, 43.29, 4.169],
      [0.0, 391.84, 33.78, 4.378],
      [0.0, 404.85, 23.38, 4.586],
      [0.0, 417.59, 12.11, 4.794],
      [0.0, 420.0, 9.85, 4.834],
      [0.0, 430.07, 0.0, 5.003],
    ],
    fielded: false,
    fielderId: null,
    fieldingType: 'HOME_RUN',
    fielderStart: null,
    interceptPoint: null,
  },
];

/**
 * Advances or freezes animation elapsed time based on pause state.
 */
export function stepAnimationElapsed(
  currentElapsed: number,
  delta: number,
  isPaused: boolean,
): number {
  if (isPaused) {
    return currentElapsed;
  }
  return currentElapsed + delta;
}

/**
 * Computes remaining lifecycle duration upon pause, safely clamped to at least 100ms.
 */
export function calculateRemainingLifecycleMs(
  totalOrRemainingMs: number,
  elapsedMs: number,
): number {
  return Math.max(100, Math.round(totalOrRemainingMs - elapsedMs));
}

/**
 * Resolves the full active play duration (ms) for debug playback, honoring
 * `playEndTime` when relay/cut-off throws extend past `hangTime`.
 */
export function resolveDebugPlayDurationMs(
  battedBall: Pick<ActiveBattedBallData, 'hangTime' | 'playEndTime'>,
): number {
  const hangTime =
    typeof battedBall.hangTime === 'number' && Number.isFinite(battedBall.hangTime)
      ? Math.max(battedBall.hangTime, 0)
      : 0;
  const playEndTime =
    typeof battedBall.playEndTime === 'number' && Number.isFinite(battedBall.playEndTime)
      ? battedBall.playEndTime
      : hangTime;
  return Math.max(Math.max(playEndTime, hangTime) * 1000, 50);
}

export interface DebugLifecycleCallbacks {
  onContactHandoff?: (battedBall: ActiveBattedBallData) => void;
  onLifecycleComplete: () => void;
}

export interface DebugLifecycleRunner {
  clearAllTimers: () => void;
  cancel: () => void;
  beginLaunch: () => number;
  isCurrentSeq: (seq: number) => boolean;
  schedule: (
    battedBall: ActiveBattedBallData,
    startedAt: number,
    callbacks: DebugLifecycleCallbacks,
  ) => number;
  pause: () => void;
  resume: (callbacks: Pick<DebugLifecycleCallbacks, 'onLifecycleComplete'>) => void;
  reset: (onReset?: () => void) => void;
  getRemainingMs: () => number;
}

/**
 * Manages debug hit launch sequencing, contact handoff, play-completion reset,
 * pause/resume tracking, and clean cancellation on rapid re-launch or reset.
 */
export function createDebugLifecycleRunner(
  contactDelayMs = 160,
  landingHoldMs = 1200,
): DebugLifecycleRunner {
  let seq = 0;
  let timer1: ReturnType<typeof setTimeout> | null = null;
  let timer2: ReturnType<typeof setTimeout> | null = null;
  let launchStartTime = 0;
  let remainingMs = 0;

  const clearAllTimers = () => {
    if (timer1) {
      clearTimeout(timer1);
      timer1 = null;
    }
    if (timer2) {
      clearTimeout(timer2);
      timer2 = null;
    }
  };

  const cancel = () => {
    clearAllTimers();
    seq += 1;
    remainingMs = 0;
  };

  return {
    clearAllTimers,
    cancel,
    beginLaunch: () => {
      clearAllTimers();
      seq += 1;
      return seq;
    },
    isCurrentSeq: (candidateSeq: number) => candidateSeq === seq,
    schedule: (battedBall, startedAt, callbacks) => {
      clearAllTimers();
      const elapsedFetchMs = Date.now() - startedAt;
      const remainingDelayMs = Math.max(0, contactDelayMs - elapsedFetchMs);

      timer1 = setTimeout(() => {
        timer1 = null;
        callbacks.onContactHandoff?.(battedBall);
      }, remainingDelayMs);

      const playDurationMs = resolveDebugPlayDurationMs(battedBall);
      const totalLifecycleMs = remainingDelayMs + playDurationMs + landingHoldMs;
      launchStartTime = Date.now();
      remainingMs = totalLifecycleMs;

      timer2 = setTimeout(() => {
        timer2 = null;
        remainingMs = 0;
        callbacks.onLifecycleComplete();
      }, totalLifecycleMs);

      return totalLifecycleMs;
    },
    pause: () => {
      if (timer2) {
        clearTimeout(timer2);
        timer2 = null;
      }
      const elapsedMs = Date.now() - launchStartTime;
      remainingMs = calculateRemainingLifecycleMs(remainingMs, elapsedMs);
    },
    resume: (callbacks) => {
      if (timer2) {
        clearTimeout(timer2);
        timer2 = null;
      }
      launchStartTime = Date.now();
      timer2 = setTimeout(() => {
        timer2 = null;
        remainingMs = 0;
        callbacks.onLifecycleComplete();
      }, remainingMs);
    },
    reset: (onReset) => {
      cancel();
      onReset?.();
    },
    getRemainingMs: () => remainingMs,
  };
}

/**
 * Builds an ActiveBattedBallData object from a calibrated preset.
 */
export function buildActiveBattedBallFromPreset(
  preset: HitPreset,
  sequence: number,
): ActiveBattedBallData {
  return {
    id: `debug-hit-${preset.id}-${sequence}`,
    hangTime: preset.hangTime,
    samples: preset.samples,
    isGrounder: preset.isGrounder,
    landingPos: preset.landingPos,
    launchAngle: preset.launchAngle,
    apexHeight: preset.apexHeight,
    distance: preset.distance,
    fielded: preset.fielded,
    fielderId: preset.fielderId,
    fieldingType: preset.fieldingType,
    fielderStart: preset.fielderStart,
    interceptPoint: preset.interceptPoint,
    events: preset.events ?? undefined,
    backspinRpm: preset.backspinRpm ?? null,
    sidespinRpm: preset.sidespinRpm ?? null,
    fieldingRoles: preset.fieldingRoles ?? null,
  };
}

export interface BackendDebugBattedBall {
  hang_time_s: number;
  samples: [number, number, number, number][];
  launch_angle_deg: number;
  apex_height_ft: number;
  distance_ft: number;
  landing_x_ft: number;
  landing_y_ft: number;
  fielded?: boolean;
  fielder_id?: string | null;
  fielder_name?: string | null;
  fielding_type?: string | null;
  fielder_start?: [number, number] | null;
  intercept_point?: [number, number, number] | null;
  chase_speed_fps?: number | null;
  reaction_delay_s?: number | null;
  direction_angle_deg?: number | null;
  throws?: ThrowTelemetry[] | null;
  play_end_time_s?: number | null;
  possession?: PossessionTelemetry | null;
  events?: TrajectoryEvent[] | null;
  backspin_rpm?: number | null;
  sidespin_rpm?: number | null;
  fielding_roles?: FieldingRolesTelemetry | null;
}

/**
 * Builds an ActiveBattedBallData object from the authoritative backend /api/debug/hit trace.
 */
export function buildActiveBattedBallFromBackendTrace(
  preset: HitPreset,
  trace: BackendDebugBattedBall,
  sequence: number,
): ActiveBattedBallData {
  const isGrounder =
    Number.isFinite(trace.launch_angle_deg) &&
    (trace.launch_angle_deg <= 10.0 ||
      (Number.isFinite(trace.apex_height_ft) && trace.apex_height_ft < 8.0));
  const landingPos: [number, number, number] = [
    Number.isFinite(trace.landing_x_ft) ? trace.landing_x_ft : 0,
    0,
    Number.isFinite(trace.landing_y_ft) ? -trace.landing_y_ft : -50,
  ];
  return {
    id: `debug-hit-${preset.id}-${sequence}`,
    hangTime: trace.hang_time_s,
    samples: trace.samples,
    isGrounder,
    landingPos,
    launchAngle: trace.launch_angle_deg,
    apexHeight: trace.apex_height_ft,
    distance: trace.distance_ft,
    fielded: trace.fielded,
    fielderId: trace.fielder_id,
    fielderName: trace.fielder_name,
    fieldingType: trace.fielding_type,
    fielderStart: trace.fielder_start,
    interceptPoint: trace.intercept_point,
    chaseSpeedFps: trace.chase_speed_fps,
    reactionDelaySec: trace.reaction_delay_s,
    directionAngleDeg: trace.direction_angle_deg,
    throws: Array.isArray(trace.throws) ? trace.throws : undefined,
    playEndTime:
      typeof trace.play_end_time_s === 'number' && Number.isFinite(trace.play_end_time_s)
        ? trace.play_end_time_s
        : undefined,
    possession: trace.possession ?? null,
    events: Array.isArray(trace.events) ? trace.events : undefined,
    backspinRpm: trace.backspin_rpm ?? null,
    sidespinRpm: trace.sidespin_rpm ?? null,
    fieldingRoles: trace.fielding_roles ?? null,
  };
}

export interface TrajectoryTypePreset {
  id: 'grounder' | 'line_drive' | 'fly_ball' | 'high_pop';
  label: string;
  launchAngle: number;
}

export const FIELD_PICKER_TRAJECTORY_PRESETS: TrajectoryTypePreset[] = [
  { id: 'grounder', label: 'Grounder', launchAngle: -4 },
  { id: 'line_drive', label: 'Line Drive', launchAngle: 16 },
  { id: 'fly_ball', label: 'Fly Ball', launchAngle: 30 },
  { id: 'high_pop', label: 'High Pop', launchAngle: 72 },
];

const PICKER_HOME_BOTTOM_PAD = 34;
const PICKER_TOP_PAD = 12;
const PICKER_MIN_Y_FT = -40;
const PICKER_MAX_RANGE_FT = 420;

/**
 * Converts Statcast field coordinates (xFt, yFt) into Mini-Field SVG coordinates.
 */
export function statcastToSvgPoint(
  xFt: number,
  yFt: number,
  size: number = 220,
): { x: number; y: number } {
  const usableH = Math.max(40, size - PICKER_HOME_BOTTOM_PAD - PICKER_TOP_PAD);
  const scale = usableH / PICKER_MAX_RANGE_FT;
  const cx = size / 2;
  const homeY = size - PICKER_HOME_BOTTOM_PAD;
  return {
    x: roundTo(cx + xFt * scale, 1),
    y: roundTo(homeY - yFt * scale, 1),
  };
}

/**
 * Converts a tap/click inside the Mini-Field SVG back into Statcast (xFt, yFt).
 */
export function svgPointToStatcast(
  px: number,
  py: number,
  size: number = 220,
): { xFt: number; yFt: number } {
  const usableH = Math.max(40, size - PICKER_HOME_BOTTOM_PAD - PICKER_TOP_PAD);
  const scale = usableH / PICKER_MAX_RANGE_FT;
  const cx = size / 2;
  const homeY = size - PICKER_HOME_BOTTOM_PAD;
  const xFt = clamp((px - cx) / scale, -280, 280);
  const yFt = clamp((homeY - py) / scale, PICKER_MIN_Y_FT, PICKER_MAX_RANGE_FT);
  return {
    xFt: roundTo(xFt, 1),
    yFt: roundTo(yFt, 1),
  };
}

/**
 * Converts a fielding zone polygon (Statcast feet) into an SVG `points` string
 * for the 2D Mini-Field Picker.
 */
export function buildMiniFieldZoneSvgPoints(
  zone: FieldingZoneDef,
  size: number = 220,
  maxRadiusFt: number = 410,
): string {
  return buildZonePolygonStatcast(zone, maxRadiusFt)
    .map(([xFt, yFt]) => {
      const pt = statcastToSvgPoint(xFt, yFt, size);
      return `${pt.x},${pt.y}`;
    })
    .join(' ');
}
