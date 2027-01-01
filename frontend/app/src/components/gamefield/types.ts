import type { MutableRefObject } from 'react';
import type {
  BattedBallSample,
  BatSpec,
  CpuSwingPlan,
  FieldingRolesTelemetry,
  PitchAnimation,
  PlayerSummary,
  PossessionTelemetry,
  SwingInputPayload,
  ThrowTelemetry,
  TrajectoryEvent,
} from '../../types/api';
import type { ControlMode, PitchPhase } from '../../store/gameStore';
import type { GameCameraMode, ProjectedPlatePosition } from '../camera/types';
import type {
  PitchTrailLook,
  PitchTrailPreviewInput,
} from './pitchTrailProfile';
import type { TeamUniform } from './teamUniforms';

export type { GameCameraMode, ProjectedPlatePosition };

/** Calibrated visual radius of a batted baseball in Three.js scene feet (~1.8x real size for mobile visibility). */
export const DEFAULT_BATTED_BALL_RADIUS = 0.22;

export interface ActivePitchData {
  id: string;
  release: [number, number, number];
  plate: [number, number, number];
  /** Scene-space total break in feet: [hand-resolved horizontal, induced vertical]. */
  pfx: [number, number];
  flightTime: number;
  animation?: PitchAnimation | null;
  trail?: PitchTrailLook | null;
}

export interface ActiveBattedBallData {
  id: string;
  hangTime: number;
  samples: BattedBallSample[];
  isGrounder?: boolean;
  landingPos?: [number, number, number];
  launchAngle?: number;
  apexHeight?: number;
  distance?: number;
  fielded?: boolean;
  fielderId?: string | null;
  fielderName?: string | null;
  fieldingType?: string | null;
  fielderStart?: [number, number] | null;
  interceptPoint?: [number, number, number] | null;
  chaseSpeedFps?: number | null;
  reactionDelaySec?: number | null;
  directionAngleDeg?: number | null;
  throws?: ThrowTelemetry[];
  playEndTime?: number;
  possession?: PossessionTelemetry | null;
  events?: TrajectoryEvent[] | null;
  backspinRpm?: number | null;
  sidespinRpm?: number | null;
  fieldingRoles?: FieldingRolesTelemetry | null;
}

export interface BattingLayerProps {
  activePitch: ActivePitchData | null;
  pitchPhase: PitchPhase;
  inputEnabled: boolean;
  chargeRef: MutableRefObject<number>;
  pitchElapsedRef?: MutableRefObject<number>;
  batSpec?: BatSpec | null;
  batterSide?: 'L' | 'R';
  cpuSwingPlan?: CpuSwingPlan | null;
  onSwingSubmit?: (swing: SwingInputPayload) => void;
  showBat?: boolean;
}

export interface GameFieldProps {
  batter?: PlayerSummary | null;
  pitcher?: PlayerSummary | null;
  szBot?: number;
  szTop?: number;
  onPlateProjected?: (position: ProjectedPlatePosition) => void;
  activePitch?: ActivePitchData | null;
  onPitchComplete?: () => void;
  activeBattedBall?: ActiveBattedBallData | null;
  onBattedBallComplete?: () => void;
  cameraMode?: GameCameraMode;
  controlMode?: ControlMode;
  pitchPhase?: PitchPhase;
  battingInputEnabled?: boolean;
  battingChargeRef?: MutableRefObject<number>;
  batSpec?: BatSpec | null;
  batterSide?: 'L' | 'R';
  cpuSwingPlan?: CpuSwingPlan | null;
  onBattingSwingSubmit?: (swing: SwingInputPayload) => void;
  pitchPreview?: PitchTrailPreviewInput | null;
  tunnelComparisonEnabled?: boolean;
  battingUniform?: TeamUniform;
  fieldingUniform?: TeamUniform;
}
