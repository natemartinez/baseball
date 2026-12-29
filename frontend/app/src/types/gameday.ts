/**
 * MLB Gameday 2D Telemetry & Diagnostics Contract
 * Standardized 2D vertical cross-section at home plate.
 */

export interface PitchAnimation {
  /** Normalized [0, 360): 0 = pure topspin/+X, 90 = glove-side sidespin/+Y, 180 = pure backspin/-X. */
  spin_axis_deg: number;
  /** Unit spin-axis vector in catcher-view frame: +X catcher right, +Y up, +Z pitcher->catcher. */
  spin_axis: [number, number, number];
  spin_rate_rpm: number;
  angular_velocity_rad_s: number;
}

export type GamedayZoneCategory = 'HEART' | 'SHADOW' | 'CHASE' | 'WASTE';

export type PitcherAbilityTier = 'ELITE' | 'GREAT' | 'GOOD' | 'OKAY' | 'MEDIOCRE' | 'POOR';

export type TimingTier = 'PERFECT' | 'GOOD' | 'OKAY' | 'POOR';

export interface ExecutionTelemetry {
  ability_tier?: PitcherAbilityTier;
  timing_tier?: TimingTier;
  timing_label?: string;
  base_radius_inches?: number;
  executed_radius_inches?: number;
  radial_miss_inches: number;
  realized_x?: number;
  realized_z?: number;
  // camelCase variants for gameday_packet
  abilityTier?: PitcherAbilityTier;
  timingTier?: TimingTier;
  timingLabel?: string;
  baseRadiusInches?: number;
  executedRadiusInches?: number;
  radialMissInches?: number;
  realizedX?: number;
  realizedZ?: number;
}


export type SituationCategory =
  | 'NEUTRAL'
  | 'AHEAD_IN_COUNT'
  | 'BEHIND_IN_COUNT'
  | 'TWO_OUTS'
  | 'RISP'
  | 'DOUBLE_PLAY'
  | 'BASES_LOADED';

export type CountCategory = 'ALL' | 'AHEAD' | 'BEHIND' | 'FULL' | 'EVEN';

export interface Gameday2DPitchPacket {
  meta: {
    pitchNumber: number;
    pitcherName: string;
    pitcherOvr: number;
    commandRating: number;
    staminaPct: number;
    pitchesThrown: number;
    inning: number;
    isTopInning: boolean;
    count: { balls: number; strikes: number; outs: number };
    runnersOnBase: { first: boolean; second: boolean; third: boolean };
    batterName: string;
    batterId: number;
    situationCategory: SituationCategory;
    pitcherHand?: 'R' | 'L';
    armSlot?: string;
    armSlotAngleDeg?: number;
    consistency?: number;
    releaseConsistency?: number;
    motionBio?: {
      arm_slot: string;
      arm_slot_angle_deg: number;
      release_point_ft: { x: number; y: number; z: number };
    };
  };

  /** Release slot in feet (plate-centered frame, +y toward the mound). */
  release?: { x: number; y: number; z: number };

  tunneling?: {
    isTunneled: boolean;
    previousPitchId?: string | null;
    tunnelPartners: string[];
  };

  strategy: {
    repertoireProbabilities: Record<string, number>; // e.g. { "4-Seam Fastball": 0.35, "Spin Monster Sweeper": 0.45 }
    selectedPitch: string;
    dynamicModifier: number; // Current W_t decay multiplier (e.g. 1.15 for Hot, 0.82 for Cold)
    strategyName: string;
    rationale: string;
  };

  intent: {
    targetX: number; // Statcast feet relative to plate center (-0.708 to +0.708 ft rulebook)
    targetZ: number; // Statcast feet off ground (1.50 to 3.50 ft rulebook)
    intendedZone: GamedayZoneCategory;
    targetSpeedMph: number;
    isManualOverride: boolean;
  };

  execution: {
    realizedX: number; // Statcast feet
    realizedZ: number; // Statcast feet
    realizedSpeedMph: number;
    releaseSpeedMph?: number;
    horizontalBreakInches?: number; // RHP convention: + = glove side
    inducedVerticalBreakInches?: number; // + = ride, - = drop
    /** Hard maximum miss radius for the spray cloud (inches). */
    maxRadiusInches?: number;
    radialMissInches: number;
    deltaXInches: number;
    deltaZInches: number;
    sigmaXFeet: number;
    sigmaZFeet: number;
    isHeartZoneLeak: boolean;
    hitShadowZoneTarget: boolean;
    realizedZoneCategory: GamedayZoneCategory;
    pitchId?: string;
    spinRateRpm?: number;
    spinAxisDeg?: number;
    animation?: PitchAnimation;
    abilityTier?: PitcherAbilityTier;
    timingTier?: TimingTier;
    timingLabel?: string;
    baseRadiusInches?: number;
    executedRadiusInches?: number;
    shape?: {
      verticalApproachAngleDeg: number;
      verticalOffsetInches: number;
      rideFactor: number;
      dropFactor: number;
    };
  };

  result: {
    /** Null while the pitch is in flight (throw phase). */
    call:
      | 'BALL'
      | 'CALLED_STRIKE'
      | 'SWINGING_STRIKE'
      | 'FOUL'
      | 'IN_PLAY'
      | 'IN_PLAY_OUT'
      | 'SINGLE'
      | 'DOUBLE'
      | 'TRIPLE'
      | 'HOME_RUN'
      | null;
    isStrike: boolean;
    exitVelocityMph?: number | null;
    launchAngleDeg?: number | null;
    description: string;
  };
}

export interface CalibrationBaseline {
  commandRating: number;
  expectedShadowAccuracy: number; // Percentage, e.g. 66.2%
  expectedHeartLeaks: number; // Percentage, e.g. 5.1%
  expectedMissRadiusInches: number; // e.g. 3.12"
  expectedAheadOffspeedPct: number; // e.g. 59.8%
}

export interface CalibrationDiagnostics {
  sampleSize: number;
  actualShadowAccuracy: number;
  expectedShadowAccuracy: number;
  actualHeartLeaks: number;
  expectedHeartLeaks: number;
  actualMissRadiusInches: number;
  expectedMissRadiusInches: number;
  actualAheadOffspeedPct: number;
  expectedAheadOffspeedPct: number;
  isLeakingAlert: boolean; // Triggers when actual heart leaks exceed expected by > 2.0%
}

export interface GamedayFilterOptions {
  countFilter: CountCategory;
  situationFilter: string; // 'ALL' | SituationCategory
  batterFilter: string; // 'ALL' | batter name
  pitchTypeFilter: string; // 'ALL' | pitch name
}
