import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  View,
  ScrollView,
  StyleSheet,
  ActivityIndicator,
  Text,
  SafeAreaView,
  StatusBar,
  TouchableOpacity,
  Animated,
  Easing,
  Platform,
  Image,
  useWindowDimensions,
} from 'react-native';
import { useShallow } from 'zustand/react/shallow';
import { useGameStore, runPreloadStep } from '../store/gameStore';
import { ErrorEnvelopeBanner } from '../components/debug/ErrorEnvelopeBanner';
import { ScoreboardControlsWidget } from '../components/hud/ScoreboardControlsWidget';
import {
  StrikeZoneGridWidget,
  STRIKE_ZONE_GRID_CONTENT_SIZE,
  STRIKE_ZONE_GRID_CONTENT_TOP,
  STRIKE_ZONE_WIDGET_SIZE,
  STRIKE_ZONE_WIDGET_WIDTH,
} from '../components/hud/StrikeZoneGridWidget';
import { PlateMatchupOverlay } from '../components/hud/PlateMatchupOverlay';
import { computePlateMatchupTop } from '../components/hud/plateMatchupState';
import { computeHudScale } from '../components/hud/hudScale';
import {
  resolveRecommendedTarget,
  resolveSidePitchSelectorLayout,
  SIDE_PITCH_SELECTOR_MAX_WIDTH,
  SIDE_PITCH_SELECTOR_MIN_WIDTH,
  buildPitchInfoRows,
  type WidgetViewMode,
} from '../components/hud/pitchSelectorState';
import {
  resolvePitchRatingState,
  starQuartersToEffectiveness,
  type PitchRatingState,
} from '../services/pitchRatingModel';
import { GameField } from '../components/gamefield/GameField';
import { resolveBatterSide } from '../components/gamefield/battingMath';
import type {
  ActiveBattedBallData,
  ActivePitchData,
} from '../components/gamefield/types';
import {
  CAMERA_SEQUENCE_ENABLED,
  resolveGameCameraMode,
  type GameCameraMode,
  type ProjectedPlatePosition,
} from '../components/camera';
import type {
  BattedBallTelemetry,
  PitchDetails,
  SwingInputPayload,
  TimingTier,
  ExecutionTelemetry,
  PitcherAbilityTier,
} from '../types/api';
import { LineupDialogWidget } from '../components/menus/LineupDialogWidget';
import { RotationBullpenDialogWidget } from '../components/menus/RotationBullpenDialogWidget';
import { PitchSelectorWidget, PitcherMetersSection, PitchInfoPanel } from '../components/hud/PitchSelectorWidget';
import { BatterMetersSection, BatterInfoPanel } from '../components/hud/BatterInfoWidget';
import {
  resolveBatterHandednessStateProfile,
  resolveInfoBoxHiddenOffset,
} from '../components/hud/playerInfoLayout';
import { resolvePitchAnimation } from '../components/common/pitchAnimationResolver';
import { StrategyMenuModal } from '../components/menus/StrategyMenuModal';
import { PitchFeedModal } from '../components/menus/PitchFeedModal';
import { PitchTrajectoryModal } from '../components/menus/PitchTrajectoryModal';
import { SettingsMenuModal } from '../components/menus/SettingsMenuModal';
import { TeamSelectionModal } from '../components/menus/TeamSelectionModal';
import { PlayerCardModal } from '../components/menus/PlayerCardModal';
import { SwingMeterWidget } from '../components/hud/SwingMeterWidget';
import { BattingDrillHud } from '../components/hud/BattingDrillHud';
import { RunnerDecisionPanel } from '../components/hud/RunnerDecisionPanel';
import { BattingDrillModal } from '../components/menus/BattingDrillModal';
import { HitTestLauncher } from '../components/debug/HitTestLauncher';
import {
  ZONE_Z_BOT,
  ZONE_Z_TOP,
  getZoneNominalTarget,
  getAbilityTier,
  resolveZoneBounds,
} from '../services/gamedayMath';
import { calculateConfidenceEffectiveCommand } from '../services/confidenceModel';
import { computeBaselineEffectiveness, calculateCombinedEffectiveCommand } from '../services/effectivenessModel';
import {
  movementForPitch,
  resolveHorizontalBreakInches,
  type PitcherHand,
} from '../services/pitchTrajectory';
import {
  resolvePitchTrailLook,
  type PitchTrailPreviewInput,
} from '../components/gamefield/pitchTrailProfile';
import { resolvePitcherThrowingShoulder } from '../components/gamefield/pitcherRelease';
import { resolvePlayEndTime } from '../components/gamefield/playTimeline';
import { resolveTeamUniform } from '../components/gamefield/teamUniforms';
import { Colors } from '../theme/colors';

import {
  isValidBattedBallTrace,
  resolveBattedBallTelemetryForDisplay,
} from '../services/battedBallValidation';
export { isValidBattedBallTrace };

const RESULT_CAMERA_HOLD_MS = 1600;
const BATTED_BALL_CONTACT_DELAY_MS = 50;
const TUNNEL_COMPARISON_ENABLED = false;
const EMPTY_PITCH_RATINGS: Record<string, PitchRatingState> = {};
const SHOW_DEBUG_TOOLS =
  (typeof __DEV__ !== 'undefined' && __DEV__) ||
  process.env['EXPO_PUBLIC_ENABLE_DEBUG_TOOLS'] === 'true';
const SHOW_PLATE_MATCHUP_OVERLAY = false;
const PITCH_INFO_ICON = require('../../assets/pitch_info_icon.png');
const BATTER_INFO_ICON = require('../../assets/batter_info_icon.png');

/**
 * BaseballSimScreen — Root screen of the simulation client.
 * Ported from BaseballSimScreen.kt / GameViewModel.
 *
 * Assembles all 7 widgets into a scrollable vertical layout matching the
 * original Jetpack Compose scaffold.
 */
export function BaseballSimScreen() {
  const { height: screenHeight, width: screenWidth } = useWindowDimensions();
  // Granular store subscriptions: separate action methods from reactive UI state
  const {
    // Data
    gameState,
    pitchFeed,
    currentAtBatPitches,
    latestPitch,
    pitchPhase,
    pendingThrow,
    pendingResolution,
    lineups,
    rotations,
    selectedPitchName,
    selectedTargetZone,
    customTargetCoords,
    isLineupDialogOpen,
    isRotationDialogOpen,
    activeSeed,
    controlMode,
    battingDrill,
    isBattingDrillOpen,
    isSettingsMenuOpen,
    isPitchFeedOpen,
    isStrategyMenuOpen,
    isTrajectoryOpen,
    isPlayerCardModalOpen,
    loadingState,
    isPitching,
    errorMessage,
    errorEnvelope,
    pitcherStamina,
    pitcherConfidence,
    pitcherPitchRatings,
  } = useGameStore(
    useShallow((s) => ({
      gameState: s.gameState,
      pitchFeed: s.pitchFeed,
      currentAtBatPitches: s.currentAtBatPitches,
      latestPitch: s.latestPitch,
      pitchPhase: s.pitchPhase,
      pendingThrow: s.pendingThrow,
      pendingResolution: s.pendingResolution,
      lineups: s.lineups,
      rotations: s.rotations,
      selectedPitchName: s.selectedPitchName,
      selectedTargetZone: s.selectedTargetZone,
      customTargetCoords: s.customTargetCoords,
      isLineupDialogOpen: s.isLineupDialogOpen,
      isRotationDialogOpen: s.isRotationDialogOpen,
      activeSeed: s.activeSeed,
      controlMode: s.controlMode,
      battingDrill: s.battingDrill,
      isBattingDrillOpen: s.isBattingDrillOpen,
      isSettingsMenuOpen: s.isSettingsMenuOpen,
      isPitchFeedOpen: s.isPitchFeedOpen,
      isStrategyMenuOpen: s.isStrategyMenuOpen,
      isTrajectoryOpen: s.isTrajectoryOpen,
      isPlayerCardModalOpen: s.isPlayerCardModalOpen,
      loadingState: s.loadingState,
      isPitching: s.isPitching,
      errorMessage: s.errorMessage,
      errorEnvelope: s.errorEnvelope,
      pitcherStamina: s.pitcherStamina,
      pitcherConfidence: s.pitcherConfidence,
      pitcherPitchRatings: s.pitcherPitchRatings,
    })),
  );

  const {
    // Actions
    loadInitialState,
    startNewGame,
    throwPitch,
    prefetchResolvePitch,
    resolvePitch,
    revealPitch,
    beginBattedBall,
    completeBattedBall,
    swapLineup,
    swapRotation,
    toggleSettingsMenu,
    toggleTeamSelection,
    togglePlayerCardModal,
    throwDrillPitch,
    setBattingDrillOpen,
    setSelectedPitchName,
    setSelectedTargetZone,
    setGloveTarget,
    setLineupDialogOpen,
    setRotationDialogOpen,
    clearError,
  } = useGameStore(
    useShallow((s) => ({
      loadInitialState: s.loadInitialState,
      startNewGame: s.startNewGame,
      throwPitch: s.throwPitch,
      prefetchResolvePitch: s.prefetchResolvePitch,
      resolvePitch: s.resolvePitch,
      revealPitch: s.revealPitch,
      beginBattedBall: s.beginBattedBall,
      completeBattedBall: s.completeBattedBall,
      swapLineup: s.swapLineup,
      swapRotation: s.swapRotation,
      toggleSettingsMenu: s.toggleSettingsMenu,
      toggleTeamSelection: s.toggleTeamSelection,
      togglePlayerCardModal: s.togglePlayerCardModal,
      throwDrillPitch: s.throwDrillPitch,
      setBattingDrillOpen: s.setBattingDrillOpen,
      setSelectedPitchName: s.setSelectedPitchName,
      setSelectedTargetZone: s.setSelectedTargetZone,
      setGloveTarget: s.setGloveTarget,
      setLineupDialogOpen: s.setLineupDialogOpen,
      setRotationDialogOpen: s.setRotationDialogOpen,
      clearError: s.clearError,
    })),
  );

  const [isPreloading, setIsPreloading] = useState(true);
  const [preloadStep, setPreloadStep] = useState(
    'Pre-loading teams, rosters & strategy profiles...',
  );
  const [preloadError, setPreloadError] = useState<string | null>(null);

  const handlePreload = useCallback(async () => {
    setIsPreloading(true);
    setPreloadError(null);
    setPreloadStep('Pre-loading teams, rosters & strategy profiles...');
    const result = await runPreloadStep(async () => {
      await loadInitialState();
      const state = useGameStore.getState();
      if (state.loadingState === 'error' || (!state.gameState && state.errorMessage)) {
        throw new Error(
          state.errorMessage || 'Unable to connect to Flask backend on port 5050.',
        );
      }
    });
    setIsPreloading(result.isPreloading);
    setPreloadError(result.preloadError);
  }, [loadInitialState]);

  useEffect(() => {
    void handlePreload();
  }, [handlePreload]);

  const [plateProjection, setPlateProjection] = useState<ProjectedPlatePosition | null>(null);
  const handlePlateProjected = useCallback((position: ProjectedPlatePosition) => {
    setPlateProjection(position);
  }, []);

  const [activePitch, setActivePitch] = useState<ActivePitchData | null>(null);
  const [activeBattedBall, setActiveBattedBall] =
    useState<ActiveBattedBallData | null>(null);
  const pitchSequence = useRef(0);
  const battedBallSequence = useRef(0);
  const lastAnimatedPitchRef = useRef<PitchDetails | null>(null);
  const revealedResolutionRef = useRef<unknown>(null);
  const animatedBattedBallTraceRef = useRef<BattedBallTelemetry | null>(null);
  const battingChargeRef = useRef(0);
  const pendingSwingInputRef = useRef<SwingInputPayload | null>(null);
  const [resultCameraHold, setResultCameraHold] = useState(false);
  const [manualCameraMode, setManualCameraMode] = useState<GameCameraMode>('PITCH');

  const fieldHudAnim = useRef(new Animated.Value(1)).current;
  const pitcherInfoSlideAnim = useRef(new Animated.Value(0)).current;
  const batterInfoSlideAnim = useRef(new Animated.Value(0)).current;

  useEffect(() => {
    if (isPlayerCardModalOpen) {
      Animated.timing(fieldHudAnim, {
        toValue: 0,
        duration: 100,
        useNativeDriver: Platform.OS !== 'web',
      }).start();
    } else {
      Animated.timing(fieldHudAnim, {
        toValue: 1,
        duration: 120,
        useNativeDriver: Platform.OS !== 'web',
      }).start();
    }
  }, [isPlayerCardModalOpen, fieldHudAnim]);

  const pendingBattedBall = pendingResolution?.pitch_details?.batted_ball;
  const hasPendingBattedBall = isValidBattedBallTrace(pendingBattedBall);

  const [debugCameraMode, setDebugCameraMode] = useState<GameCameraMode | null>(null);

  const isGrounder =
    activeBattedBall?.isGrounder ??
    (pendingBattedBall
      ? Number.isFinite(pendingBattedBall.launch_angle_deg) &&
        (pendingBattedBall.launch_angle_deg <= 10.0 ||
          (Number.isFinite(pendingBattedBall.apex_height_ft) &&
            pendingBattedBall.apex_height_ft < 8.0))
      : false);

  // Pitch -> Contact -> Result. The automatic follow camera engages when the
  // batted ball takes flight in BATTED_BALL and holds through the result reveal.
  const cameraMode: GameCameraMode =
    debugCameraMode ??
    resolveGameCameraMode(
      pitchPhase,
      Boolean(activeBattedBall || (pitchPhase === 'BATTED_BALL' && hasPendingBattedBall)),
      resultCameraHold,
      manualCameraMode,
      undefined,
      isGrounder,
    );
  const isBattedBallCameraActive = cameraMode === 'TRACKING' || cameraMode === 'GROUNDER';

  const handleToggleCamera = useCallback(() => {
    setManualCameraMode((prev) => (prev === 'PITCH' ? 'BIRDSEYE' : 'PITCH'));
  }, []);

  const battingMode = controlMode === 'BATTING';
  const battingModalOpen =
    isBattingDrillOpen ||
    isSettingsMenuOpen ||
    isPitchFeedOpen ||
    isStrategyMenuOpen ||
    isTrajectoryOpen ||
    isLineupDialogOpen ||
    isRotationDialogOpen ||
    isPlayerCardModalOpen;
  const battingInputEnabled =
    battingMode && cameraMode === 'PITCH' && !isBattedBallCameraActive && !battingModalOpen;

  // Batting Practice auto-feed: the playlist is thrown without the player
  // touching the pitch selector. Wait for the result/camera hold, and never
  // fire while paused, in a modal, or during another pitch.
  useEffect(() => {
    if (!battingMode || !battingDrill?.active || !battingDrill.playing) return;
    if (battingDrill.entries.length === 0) return;
    if (pitchPhase !== 'IDLE' || isPitching || resultCameraHold) return;
    if (battingModalOpen) return;

    const delay =
      battingDrill.pitchesThrown === 0 ? 3000 : battingDrill.intervalMs;
    const timer = setTimeout(() => {
      void throwDrillPitch();
    }, delay);
    return () => clearTimeout(timer);
  }, [
    battingMode,
    battingDrill,
    pitchPhase,
    isPitching,
    resultCameraHold,
    battingModalOpen,
    throwDrillPitch,
  ]);

  // Leaving practice must also clear any screen-local practice pitch/result
  // before the real pitching flow renders.
  useEffect(() => {
    if (controlMode === 'BATTING' && battingDrill?.active) return;
    setActivePitch(null);
    setActiveBattedBall(null);
    setResultCameraHold(false);
    animatedBattedBallTraceRef.current = null;
    pendingSwingInputRef.current = null;
  }, [controlMode, battingDrill?.active]);

  // Animate the ball flight from the throw response, before any reaction or
  // outcome is published. The ball ends at the packet's realized location, not
  // a zone center, so the 3D endpoint and the 2D marker always agree.
  useEffect(() => {
    pendingSwingInputRef.current = null;
    const pitch = pendingThrow?.pitch_details;
    if (!pitch || lastAnimatedPitchRef.current === pitch) return;
    lastAnimatedPitchRef.current = pitch;

    const packet = pitch.gameday_packet;
    const execution = packet?.execution;
    if (!execution) return;

    const fallbackMovement = movementForPitch(pitch.pitch_name);
    const pitcherHand: PitcherHand =
      packet?.meta?.pitcherHand ??
      gameState?.current_pitcher?.throws ??
      'R';
    const rawHorizontalBreakIn =
      execution.horizontalBreakInches ?? fallbackMovement.hb;
    const horizontalBreakIn = resolveHorizontalBreakInches(
      rawHorizontalBreakIn,
      pitcherHand,
    );
    const inducedVerticalBreakIn =
      execution.inducedVerticalBreakInches ?? fallbackMovement.ivb;
    const speedMph = execution.releaseSpeedMph ?? pitch.velocity_mph;
    const flightTime = speedMph > 0 ? 59.5 / (speedMph * 1.4667) : 0.414;

    // The rendered pitch starts on the pitcher model's throwing shoulder so
    // the live ball and selected-pitch preview share the same origin.
    const release = resolvePitcherThrowingShoulder(pitcherHand);

    pitchSequence.current += 1;
    const pitchAnimation =
      resolvePitchAnimation({
        ...(execution ?? {}),
        ...(pitch as unknown as Record<string, unknown>),
        animation: pitch.animation ?? execution?.animation ?? null,
      }) ??
      resolvePitchAnimation(selectedPitchItem) ??
      null;
    setActivePitch({
      id: `pitch-${packet?.meta.pitchNumber ?? pitchSequence.current}-${pitchSequence.current}`,
      release,
      plate: [execution.realizedX, execution.realizedZ, 0],
      // pfx[0] is already resolved into scene-space X for this pitcher's hand.
      pfx: [horizontalBreakIn / 12, inducedVerticalBreakIn / 12],
      flightTime,
      animation: pitchAnimation,
      trail: resolvePitchTrailLook({
        name: pitch.pitch_name,
        velocityMph: speedMph,
        spinRpm: pitch.spin_rpm,
        horizontalBreakIn: rawHorizontalBreakIn,
        verticalBreakIn: inducedVerticalBreakIn,
      }),
    });

    if (useGameStore.getState().controlMode !== 'BATTING') {
      void prefetchResolvePitch();
    }
  }, [pendingThrow, prefetchResolvePitch]);

  // The ball reached the plate: resolve contact, but do not publish the result
  // yet. The reaction beat below controls the reveal.
  const handlePitchComplete = useCallback(() => {
    if (useGameStore.getState().pitchPhase !== 'IN_FLIGHT') return;
    setActivePitch(null);
    if (controlMode === 'BATTING') {
      const swingInput = pendingSwingInputRef.current;
      pendingSwingInputRef.current = null;
      if (swingInput) {
        void resolvePitch({ batterDecision: 'SWING', swingInput });
      } else {
        void resolvePitch({ batterDecision: 'TAKE' });
      }
      return;
    }
    void resolvePitch();
  }, [controlMode, resolvePitch]);

  // Reaction beat: after the SWING/TAKE indicator has played, either start the
  // batted-ball flight or publish the result immediately when there is no trace.
  useEffect(() => {
    if (pitchPhase !== 'REACTING' || !pendingResolution) return;
    if (!pendingResolution.pitch_details) return;
    if (revealedResolutionRef.current === pendingResolution) return;
    revealedResolutionRef.current = pendingResolution;

    const isBatted = isValidBattedBallTrace(pendingResolution.pitch_details?.batted_ball);
    // Batted ball uses a crisp 50ms contact beat in batting view while the
    // follow camera smoothly lifts out of catcher view.
    const delayMs = isBatted ? BATTED_BALL_CONTACT_DELAY_MS : 650;

    const timer = setTimeout(() => {
      if (isValidBattedBallTrace(pendingResolution.pitch_details?.batted_ball)) {
        animatedBattedBallTraceRef.current =
          pendingResolution.pitch_details?.batted_ball ?? null;
        beginBattedBall();
      } else {
        revealPitch();
      }
    }, delayMs);
    return () => clearTimeout(timer);
  }, [pitchPhase, pendingResolution, revealPitch, beginBattedBall]);

  useEffect(() => {
    if (pitchPhase !== 'BATTED_BALL') return;
    const trace = pendingResolution?.pitch_details?.batted_ball;
    if (!isValidBattedBallTrace(trace)) {
      completeBattedBall();
      return;
    }

    battedBallSequence.current += 1;
    const isGrounder =
      Number.isFinite(trace.launch_angle_deg) &&
      (trace.launch_angle_deg <= 10.0 || (Number.isFinite(trace.apex_height_ft) && trace.apex_height_ft < 8.0));
    const landingPos: [number, number, number] = [
      Number.isFinite(trace.landing_x_ft) ? trace.landing_x_ft : 0,
      0,
      Number.isFinite(trace.landing_y_ft) ? -trace.landing_y_ft : -50,
    ];

    setActiveBattedBall({
      id: `batted-${battedBallSequence.current}`,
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
      playEndTime: resolvePlayEndTime(trace),
      possession: trace.possession ?? null,
      events: Array.isArray(trace.events) ? trace.events : undefined,
      backspinRpm: trace.backspin_rpm ?? null,
      sidespinRpm: trace.sidespin_rpm ?? null,
      fieldingRoles: trace.fielding_roles ?? null,
    });

    const timeoutMs = Math.min(
      20000,
      Math.max(500, (resolvePlayEndTime(trace) + 1.0) * 1000),
    );
    const timer = setTimeout(() => {
      // The canvas is not trusted to report completion; hold the bird's-eye
      // shot through the reveal anyway. Read the live phase so a completion
      // that already ran does not unmount the retained visual.
      if (useGameStore.getState().pitchPhase !== 'BATTED_BALL') return;
      setResultCameraHold(true);
      completeBattedBall();
    }, timeoutMs);

    return () => clearTimeout(timer);
  }, [pitchPhase, pendingResolution, completeBattedBall]);

  // One-shot result hold after the reveal, then back to the pitch camera.
  // Guard against debug camera overrides from HitTestLauncher so debug launches own their timing.
  useEffect(() => {
    if (pitchPhase !== 'IDLE' || !resultCameraHold || debugCameraMode !== null) return;
    const timer = setTimeout(() => {
      setResultCameraHold(false);
      setActiveBattedBall(null);
    }, RESULT_CAMERA_HOLD_MS);
    return () => clearTimeout(timer);
  }, [pitchPhase, resultCameraHold, debugCameraMode]);

  // A new pitch always returns to the pitch camera and drops any retained
  // batted-ball visual. Reset/clear paths also land here.
  useEffect(() => {
    if (pitchPhase !== 'IN_FLIGHT' && pitchPhase !== 'RESOLVING') return;
    setResultCameraHold(false);
    setActiveBattedBall(null);
    animatedBattedBallTraceRef.current = null;
  }, [pitchPhase]);

  // simAtBat and reset swap latestPitch without playing a flight, so a hold
  // must not survive a trace that is not the one that was animated.
  useEffect(() => {
    const trace = latestPitch?.batted_ball ?? null;
    if (trace === animatedBattedBallTraceRef.current) return;
    setResultCameraHold(false);
    setActiveBattedBall(null);
    animatedBattedBallTraceRef.current = null;
  }, [latestPitch]);

  // Clear a retained visual if the phase drops to IDLE without a hold
  // (for example clearPendingPitch). Guard against clearing active debug hits.
  useEffect(() => {
    if (pitchPhase !== 'IDLE' || resultCameraHold || debugCameraMode !== null) return;
    if (activeBattedBall) setActiveBattedBall(null);
  }, [pitchPhase, resultCameraHold, debugCameraMode, activeBattedBall]);

  const handleBattedBallComplete = useCallback(() => {
    // Read the live phase: a stale completion callback can arrive after the
    // store has already moved on (reveal, reset, or a new pitch).
    if (useGameStore.getState().pitchPhase !== 'BATTED_BALL') return;
    // Set the hold before the store flips to IDLE; the derived camera mode is
    // evaluated on the next render and would otherwise flicker to PITCH.
    setResultCameraHold(true);
    // Keep the ball, arc, and ring mounted through the hold.
    completeBattedBall();
  }, [completeBattedBall]);

  const handleLaunchDebugBattedBall = useCallback((battedBall: ActiveBattedBallData) => {
    setActiveBattedBall(battedBall);
  }, []);

  const handleSetDebugCameraMode = useCallback((mode: GameCameraMode | null) => {
    setDebugCameraMode(mode);
  }, []);

  const handleSetDebugCameraHold = useCallback((hold: boolean) => {
    setResultCameraHold(hold);
  }, []);

  const handleResetDebugHit = useCallback(() => {
    setActiveBattedBall(null);
    setDebugCameraMode(null);
    setResultCameraHold(false);
  }, []);

  const handleBattingSwingSubmit = useCallback(
    (swing: SwingInputPayload) => {
      if (useGameStore.getState().pitchPhase !== 'IN_FLIGHT') return;
      pendingSwingInputRef.current = swing;
      void prefetchResolvePitch({ batterDecision: 'SWING', swingInput: swing });
    },
    [prefetchResolvePitch],
  );

  const [pitchRadiusVisible, setPitchRadiusVisible] = useState(false);
  const [pitchSelectorViewMode, setPitchSelectorViewMode] =
    useState<WidgetViewMode>('chips');
  const [showPitchInfo, setShowPitchInfo] = useState(false);
  const [showBatterInfo, setShowBatterInfo] = useState(false);
  const [isPitchInfoCollapsed, setIsPitchInfoCollapsed] = useState(false);
  const [isBatterInfoCollapsed, setIsBatterInfoCollapsed] = useState(false);

  const handleSelectPitchName = useCallback(
    (name: string) => {
      setSelectedPitchName(name);
      setPitchRadiusVisible(true);
    },
    [setSelectedPitchName],
  );

  const currentBatter = gameState?.current_batter;
  const currentPitcher = gameState?.current_pitcher;

  const pitcherId = currentPitcher?.id;
  const prevPitcherIdRef = useRef(pitcherId);
  useEffect(() => {
    if (prevPitcherIdRef.current !== pitcherId) {
      prevPitcherIdRef.current = pitcherId;
      setPitchRadiusVisible(false);
    }
  }, [pitcherId]);

  useEffect(() => {
    if (pitchPhase !== 'IDLE' || isPitching) {
      setPitchRadiusVisible(false);
    }
  }, [pitchPhase, isPitching]);

  const selectedPitchItem = useMemo(
    () => currentPitcher?.arsenal?.find((p) => p.name === selectedPitchName) ?? null,
    [currentPitcher?.arsenal, selectedPitchName],
  );
  const selectedPitchAnimation = useMemo(
    () => resolvePitchAnimation(selectedPitchItem),
    [selectedPitchItem],
  );

  const currentPitcherId = currentPitcher?.id;
  const staminaPct = currentPitcherId ? (pitcherStamina[currentPitcherId] ?? 100) : 100;
  const currentPitcherConfMap = currentPitcherId ? (pitcherConfidence[currentPitcherId] ?? {}) : {};
  const holisticConfidence = currentPitcherConfMap['overall'] ?? 50;

  const currentPitcherRatingStore = currentPitcherId
    ? (pitcherPitchRatings[currentPitcherId] ?? EMPTY_PITCH_RATINGS)
    : EMPTY_PITCH_RATINGS;
  const currentPitcherRatings = useMemo(() => {
    const map: Record<string, PitchRatingState> = {};
    for (const item of currentPitcher?.arsenal ?? []) {
      map[item.name] = resolvePitchRatingState(
        item,
        currentPitcherRatingStore[item.name],
        currentPitcher?.control ?? 75,
      );
    }
    return map;
  }, [currentPitcher?.arsenal, currentPitcherRatingStore, currentPitcher?.control]);
  const currentPitcherEffMap = useMemo(() => {
    const map: Record<string, number> = {};
    for (const [name, rating] of Object.entries(currentPitcherRatings)) {
      map[name] = starQuartersToEffectiveness(rating.starQuarters);
    }
    return map;
  }, [currentPitcherRatings]);
  const pitchInfoRows = useMemo(
    () =>
      buildPitchInfoRows(currentPitcher?.arsenal, {
        pitchRatings: currentPitcherRatings,
        pitcherControl: currentPitcher?.control ?? 75,
      }),
    [currentPitcher?.arsenal, currentPitcherRatings, currentPitcher?.control],
  );
  const activeEffectiveness =
    selectedPitchName && currentPitcherEffMap[selectedPitchName] != null
      ? currentPitcherEffMap[selectedPitchName]
      : (selectedPitchItem
        ? computeBaselineEffectiveness(
          selectedPitchItem.velocity_mph ?? 93,
          selectedPitchItem.break_rating ?? 75,
          selectedPitchItem.spin_rpm ?? 2400,
          selectedPitchItem.control_rating ?? 75,
        )
        : 80.0);

  const handleThrowPitch = useCallback(
    (timingTier: TimingTier, timingLabel: string) => {
      setPitchRadiusVisible(false);
      void throwPitch(timingTier, timingLabel, activeEffectiveness);
    },
    [throwPitch, activeEffectiveness],
  );

  const resultVisible = pitchPhase === 'IDLE';

  const executionTelemetry: ExecutionTelemetry | null = useMemo(() => {
    if (pendingThrow?.execution) return pendingThrow.execution;
    if (pendingThrow?.pitch_details?.execution) return pendingThrow.pitch_details.execution;
    if (pendingThrow?.pitch_details?.gameday_packet?.execution) {
      return pendingThrow.pitch_details.gameday_packet.execution as unknown as ExecutionTelemetry;
    }
    return null;
  }, [pendingThrow]);

  const realizedLocation = useMemo(() => {
    if (!executionTelemetry) return null;
    const rx = executionTelemetry.realized_x ?? executionTelemetry.realizedX;
    const rz = executionTelemetry.realized_z ?? executionTelemetry.realizedZ;
    if (rx != null && rz != null) return { x: rx, z: rz };
    return null;
  }, [executionTelemetry]);

  const isPitchExecutionActive =
    isPitching || loadingState === 'loading' || pitchPhase !== 'IDLE' || Boolean(resultCameraHold);
  const isPitchInfoHidden = isPitchExecutionActive || isPitchInfoCollapsed;
  const isBatterInfoHidden = isPitchExecutionActive || isBatterInfoCollapsed;

  useEffect(() => {
    Animated.timing(pitcherInfoSlideAnim, {
      toValue: isPitchInfoHidden ? 1 : 0,
      duration: isPitchInfoHidden ? 220 : 260,
      easing: isPitchInfoHidden
        ? Easing.in(Easing.cubic)
        : Easing.out(Easing.cubic),
      useNativeDriver: Platform.OS !== 'web',
    }).start();
  }, [isPitchInfoHidden, pitcherInfoSlideAnim]);

  useEffect(() => {
    Animated.timing(batterInfoSlideAnim, {
      toValue: isBatterInfoHidden ? 1 : 0,
      duration: isBatterInfoHidden ? 220 : 260,
      easing: isBatterInfoHidden
        ? Easing.in(Easing.cubic)
        : Easing.out(Easing.cubic),
      useNativeDriver: Platform.OS !== 'web',
    }).start();
  }, [isBatterInfoHidden, batterInfoSlideAnim]);

  const isLoading =
    isPreloading || (loadingState === 'loading' && !isPitching && !gameState);

  if (isLoading) {
    return (
      <View style={styles.loadingContainer}>
        <ActivityIndicator size="large" color={Colors.green} />
        <Text style={styles.loadingText}>
          {isPreloading ? preloadStep : 'Initializing Simulation Engine...'}
        </Text>
      </View>
    );
  }

  if (preloadError || (!gameState && loadingState === 'error')) {
    return (
      <View style={styles.loadingContainer}>
        <Text style={styles.disconnectedTitle}>⚠️ Simulation Backend Offline</Text>
        <Text style={styles.disconnectedSubtitle}>
          {preloadError ||
            errorMessage ||
            'Unable to connect to Flask backend on port 5050.'}
        </Text>
        <TouchableOpacity
          style={styles.reconnectBtn}
          onPress={() => void handlePreload()}
          activeOpacity={0.8}
        >
          <Text style={styles.reconnectBtnText}>🔄 RECONNECT TO BACKEND</Text>
        </TouchableOpacity>
      </View>
    );
  }

  const resolvedBatterSide = resolveBatterSide(
    currentBatter?.handedness,
    currentPitcher?.throws,
  );
  const batterSzBot = currentBatter?.sz_bot;
  const batterSzTop = currentBatter?.sz_top;
  const commandRating = selectedPitchItem?.command ?? selectedPitchItem?.control_rating ?? currentPitcher?.control ?? 75;
  const defaultGlove = getZoneNominalTarget(
    selectedTargetZone || 'heart',
    batterSzBot,
    batterSzTop,
    resolvedBatterSide,
  );
  const packetAim = pendingThrow?.pitch_details.gameday_packet?.intent ?? latestPitch?.gameday_packet?.intent;
  const resolvedAim =
    (pitchPhase !== 'IDLE' || Boolean(activePitch)) &&
      packetAim &&
      Number.isFinite(packetAim.targetX) &&
      Number.isFinite(packetAim.targetZ)
      ? { x: packetAim.targetX, z: packetAim.targetZ }
      : null;
  const gloveTarget =
    customTargetCoords ?? resolvedAim ?? { x: defaultGlove.x, z: defaultGlove.z };
  const reactionDecision =
    pitchPhase === 'REACTING'
      ? pendingResolution?.pitch_details?.batter_decision ?? null
      : null;

  const selectedPitchConfidence = currentPitcherConfMap[selectedPitchName] ?? holisticConfidence;
  const effectiveCommand = calculateCombinedEffectiveCommand(
    commandRating,
    selectedPitchConfidence,
    activeEffectiveness,
    selectedPitchItem?.id || selectedPitchName,
  );
  const pitcherAbilityTier = getAbilityTier(effectiveCommand);

  const battedBallTelemetry: BattedBallTelemetry | null =
    resolveBattedBallTelemetryForDisplay({
      pitchPhase,
      latestTrace: latestPitch?.batted_ball,
    });

  // Project the HUD onto the 3D strike zone so the glove marker and the pitch
  // endpoint share the same screen position. The 3D zone is wider/taller in
  // perspective, so use independent horizontal/vertical scales.
  const zoneTopPx = (plateProjection?.zoneTopRatio ?? 0.536) * screenHeight;
  const zoneBottomPx = (plateProjection?.zoneBottomRatio ?? 0.782) * screenHeight;
  const zoneWidthPx = (plateProjection?.zoneWidthRatio ?? 0.38) * screenWidth;
  const rawStrikeZoneScaleX =
    zoneWidthPx > 0 ? zoneWidthPx / STRIKE_ZONE_GRID_CONTENT_SIZE : 1;
  const rawStrikeZoneScaleY =
    zoneBottomPx > zoneTopPx
      ? (zoneBottomPx - zoneTopPx) / STRIKE_ZONE_GRID_CONTENT_SIZE
      : 1;
  const strikeZoneScaleX = Number.isFinite(rawStrikeZoneScaleX) ? rawStrikeZoneScaleX : 1;
  const strikeZoneScaleY = Number.isFinite(rawStrikeZoneScaleY) ? rawStrikeZoneScaleY : 1;
  const scaledStrikeZoneHeight = STRIKE_ZONE_WIDGET_SIZE * strikeZoneScaleY;
  const scaledStrikeZoneWidth = STRIKE_ZONE_WIDGET_WIDTH * strikeZoneScaleX;
  const strikeZoneTop =
    zoneTopPx - STRIKE_ZONE_GRID_CONTENT_TOP * strikeZoneScaleY;

  // Place the pitch selector beside the strike zone when the viewport leaves
  // enough room; otherwise keep the bottom footer as the narrow-screen fallback.
  const strikeZoneLeft = screenWidth / 2 - scaledStrikeZoneWidth / 2;
  const strikeZoneRight = screenWidth / 2 + scaledStrikeZoneWidth / 2;
  const isGameOver = Boolean(gameState?.game_over);

  const previewPitcherHand: PitcherHand = currentPitcher?.throws === 'L' ? 'L' : 'R';
  const previewRelease = resolvePitcherThrowingShoulder(previewPitcherHand);
  // Kept as a plain object because this screen returns early during loading;
  // PitchTrailPreview memoizes on the consumed scalar fields instead of identity.
  const pitchPreview: PitchTrailPreviewInput | null =
    selectedPitchItem &&
    currentPitcher &&
    controlMode === 'PITCHING' &&
    pitchPhase === 'IDLE' &&
    !isGameOver &&
    !isPitching
      ? {
          pitch: selectedPitchItem,
          pitcherHand: previewPitcherHand,
          release: previewRelease,
          target: { x: gloveTarget.x, z: gloveTarget.z },
          effectiveness: activeEffectiveness,
        }
      : null;
  const homeTeamName = gameState?.home_team ?? 'New York Mets';
  const awayTeamName = gameState?.away_team ?? 'New York Yankees';
  const isHomeBatting = gameState?.top_bottom === 'BOT';
  const battingUniform = resolveTeamUniform(
    isHomeBatting ? homeTeamName : awayTeamName,
  );
  const fieldingUniform = resolveTeamUniform(
    isHomeBatting ? awayTeamName : homeTeamName,
  );

  const recommendedTarget =
    pitchSelectorViewMode === 'chips' &&
    pitchPhase === 'IDLE' &&
    !isGameOver &&
    !isPitching &&
    !battingMode &&
    controlMode === 'PITCHING'
      ? resolveRecommendedTarget(
          gameState?.strategy_intent?.recommended_zone,
          resolvedBatterSide,
          batterSzBot,
          batterSzTop,
        )
      : null;
  const hudScale = computeHudScale(screenWidth, screenHeight);
  const sidePitchSelectorLayout = resolveSidePitchSelectorLayout({
    batterSide: resolvedBatterSide,
    strikeZoneLeft,
    strikeZoneRight,
    screenWidth,
    maxWidth: SIDE_PITCH_SELECTOR_MAX_WIDTH * hudScale,
    minWidth: SIDE_PITCH_SELECTOR_MIN_WIDTH * hudScale,
  });
  const sidePitchSelectorWidth = sidePitchSelectorLayout.width / hudScale;
  const showSidePitchSelector =
    Boolean(currentPitcher) && sidePitchSelectorLayout.show;
  const [activeZoneBot, activeZoneTop] = resolveZoneBounds(batterSzBot, batterSzTop);
  const activeZoneHeightFt = activeZoneTop - activeZoneBot;
  const defaultZoneHeightFt = ZONE_Z_TOP - ZONE_Z_BOT;
  const zoneHeightPx = Math.max(0, zoneBottomPx - zoneTopPx);
  const referenceZoneHeightPx =
    activeZoneHeightFt > 0
      ? zoneHeightPx * (defaultZoneHeightFt / activeZoneHeightFt)
      : zoneHeightPx;
  const zoneMidPx = (zoneTopPx + zoneBottomPx) / 2;
  const playerInfoCollapsedHeight = 112;
  const sideSelectorBottomLimit = Math.max(
    12 * hudScale,
    screenHeight - (42 + playerInfoCollapsedHeight + 12) * hudScale,
  );
  const sideSelectorMinTop = Math.max(
    12 * hudScale,
    Math.round(screenHeight * 0.14),
  );
  const sideSelectorAvailableHeight = Math.max(
    0,
    sideSelectorBottomLimit - sideSelectorMinTop,
  );
  const sidePitchSelectorMaxHeight = Math.max(
    0,
    Math.floor(sideSelectorAvailableHeight / hudScale),
  );
  const sideSelectorVisualHeight =
    Math.min(sidePitchSelectorMaxHeight, 260) * hudScale;
  const sidePitchSelectorTop = Math.max(
    sideSelectorMinTop,
    Math.min(
      zoneMidPx - sideSelectorVisualHeight / 2,
      sideSelectorBottomLimit - sideSelectorVisualHeight,
    ),
  );

  // Player info boxes sit in the bottom corners and shrink together on narrow
  // viewports so they stay side by side without overlapping.
  const playerInfoBarWidth = Math.max(
    140,
    Math.min(340, Math.floor((screenWidth / hudScale - 24 - 8) / 2)),
  );
  const playerInfoExpandedHeight = Math.min(
    240,
    Math.max(160, Math.round((screenHeight / hudScale) * 0.30)),
  );
  const pitchInfoBarHeight = showPitchInfo
    ? playerInfoExpandedHeight
    : playerInfoCollapsedHeight;
  const batterInfoBarHeight = showBatterInfo
    ? playerInfoExpandedHeight
    : playerInfoCollapsedHeight;

  const batterHandednessProfile = resolveBatterHandednessStateProfile(
    currentBatter?.handedness,
    currentPitcher?.throws,
  );
  const pitcherInfoSide = batterHandednessProfile.pitcherSide;
  const batterInfoSide = batterHandednessProfile.batterSide;
  const pitcherInfoPositionStyle =
    pitcherInfoSide === 'left'
      ? { left: Math.round(12 * hudScale) }
      : { right: Math.round(12 * hudScale) };
  const batterInfoPositionStyle =
    batterInfoSide === 'left'
      ? { left: Math.round(12 * hudScale) }
      : { right: Math.round(12 * hudScale) };
  const pitcherInfoHiddenOffset = resolveInfoBoxHiddenOffset(
    pitcherInfoSide,
    playerInfoBarWidth * hudScale,
  );
  const batterInfoHiddenOffset = resolveInfoBoxHiddenOffset(
    batterInfoSide,
    playerInfoBarWidth * hudScale,
  );

  return (
    <View style={styles.root}>
      <StatusBar barStyle="light-content" />
      <GameField
        batter={currentBatter}
        pitcher={currentPitcher}
        onPlateProjected={handlePlateProjected}
        szBot={batterSzBot}
        szTop={batterSzTop}
        activePitch={activePitch}
        onPitchComplete={handlePitchComplete}
        activeBattedBall={activeBattedBall}
        onBattedBallComplete={handleBattedBallComplete}
        cameraMode={cameraMode}
        controlMode={controlMode}
        pitchPhase={pitchPhase}
        battingInputEnabled={battingInputEnabled}
        battingChargeRef={battingChargeRef}
        batSpec={pendingThrow?.bat_spec}
        batterSide={resolvedBatterSide}
        cpuSwingPlan={pendingThrow?.cpu_swing_plan}
        onBattingSwingSubmit={handleBattingSwingSubmit}
        pitchPreview={pitchPreview}
        tunnelComparisonEnabled={TUNNEL_COMPARISON_ENABLED}
        battingUniform={battingUniform}
        fieldingUniform={fieldingUniform}
      />

      <RunnerDecisionPanel />

      {/* All gameplay HUD is hidden while the Settings menu is open. */}
      {!isSettingsMenuOpen && (
        <>
      {/* Reaction beat: SWING/TAKE appears at the plate before the reveal. */}
      {reactionDecision && (
        <View pointerEvents="none" style={styles.reactionOverlay}>
          <Text
            style={[
              styles.reactionText,
              reactionDecision === 'SWING' ? styles.reactionSwing : styles.reactionTake,
            ]}
          >
            {reactionDecision}
          </Text>
        </View>
      )}

      {/* Neutral in-flight state: never expose the previous result. */}
      {(pitchPhase === 'IN_FLIGHT' || pitchPhase === 'RESOLVING') && (
        <View pointerEvents="none" style={styles.flightOverlay}>
          <Text style={styles.flightText}>
            {pitchPhase === 'IN_FLIGHT' ? 'PITCH IN FLIGHT' : 'AT THE PLATE'}
          </Text>
        </View>
      )}

      <SafeAreaView style={styles.safeArea}>
        {/* Error Banner */}
        {errorMessage && (
          <ErrorEnvelopeBanner
            message={errorMessage}
            errorEnvelope={errorEnvelope}
            onDismiss={clearError}
            onRetry={loadInitialState}
          />
        )}

        <ScrollView
          style={[styles.scroll, hudScale > 1 && { overflow: 'visible' }]}
          contentContainerStyle={[
            styles.scrollContent,
            hudScale > 1 && { padding: 0, gap: 0 },
          ]}
          showsVerticalScrollIndicator={false}
          scrollEnabled={hudScale <= 1}
        >
          <View
            style={
              hudScale > 1
                ? {
                    width: screenWidth / hudScale,
                    padding: 12,
                    gap: 12,
                    transform: [{ scale: hudScale }],
                    transformOrigin: 'top left',
                  }
                : undefined
            }
          >
            {/* Step 4: Main Controls Container (contains Scorebug as uppermost element) */}
            <ScoreboardControlsWidget
              gameState={gameState}
              lineups={lineups}
              latestPitch={resultVisible ? latestPitch : null}
              battedBallTelemetry={battedBallTelemetry}
              onOpenPlayerCard={() => togglePlayerCardModal(true)}
              onOpenSettings={() => toggleSettingsMenu(true)}
              onOpenTeamSelection={() => toggleTeamSelection(true)}
              onNewGame={() => startNewGame()}
              activeSeed={activeSeed}
              controlMode={controlMode}
              onOpenBattingDrill={() => setBattingDrillOpen(true)}
              cameraMode={cameraMode}
              onToggleCameraMode={handleToggleCamera}
            />
          </View>

          <View style={styles.bottomPad} />
        </ScrollView>

        {/* Pitch Selector — bottom fallback for narrow screens or when in bird's-eye view */}
        {currentPitcher &&
          !isPitchExecutionActive &&
          (!showSidePitchSelector || cameraMode === 'BIRDSEYE') &&
          !isBattedBallCameraActive &&
          !battingMode && (
          <Animated.View
            style={[styles.pitchFooter, { opacity: fieldHudAnim }]}
            pointerEvents={isPlayerCardModalOpen || isGameOver ? 'none' : 'auto'}
          >
            <PitchSelectorWidget
              pitcher={currentPitcher}
              selectedPitchName={selectedPitchName}
              recommendedPitch={gameState?.strategy_intent?.recommended_pitch}
              onSelectPitchName={handleSelectPitchName}
              onThrowPitch={handleThrowPitch}
              isActionPending={isPitchExecutionActive}
              disabled={isGameOver}
              staminaPct={staminaPct}
              confidencePct={holisticConfidence}
              pitchEffectiveness={currentPitcherEffMap}
              pitchRatings={currentPitcherRatings}
              onViewModeChange={setPitchSelectorViewMode}
            />
          </Animated.View>
        )}
      </SafeAreaView>

      {/* Strike Zone — pinned just above the plate in the GameField scene */}
      {currentBatter && cameraMode === 'PITCH' && !isBattedBallCameraActive && (
        <Animated.View
          style={[
            styles.strikeZoneOverlay,
            { top: strikeZoneTop, opacity: fieldHudAnim },
          ]}
          pointerEvents={isPlayerCardModalOpen || isGameOver ? 'none' : 'auto'}
        >
          <View
            style={[
              styles.strikeZoneScaleBox,
              { width: scaledStrikeZoneWidth, height: scaledStrikeZoneHeight },
            ]}
          >
            <View
              style={{
                flexShrink: 0,
                transform: [
                  { scaleX: strikeZoneScaleX },
                  { scaleY: strikeZoneScaleY },
                ],
                transformOrigin: 'top center',
              }}
            >
              <StrikeZoneGridWidget
                selectedZone={selectedTargetZone ?? ''}
                onSelectZone={isGameOver ? () => {} : setSelectedTargetZone}
                currentBatter={currentBatter}
                batterSide={resolvedBatterSide}
                szBot={batterSzBot}
                szTop={batterSzTop}
                latestPitch={resultVisible ? latestPitch ?? pitchFeed[0] : null}
                atBatPitches={currentAtBatPitches}
                gloveTarget={battingMode || !selectedPitchItem ? null : gloveTarget}
                commandRating={commandRating}
                onSetGloveTarget={battingMode || isGameOver ? undefined : setGloveTarget}
                coordinateScaleX={strikeZoneScaleX}
                coordinateScaleY={strikeZoneScaleY}
                variant="field"
                showPitchRadius={
                  pitchRadiusVisible && pitchPhase === 'IDLE' && !isPitching && !battingMode
                }
                recommendedTarget={recommendedTarget}
                executionTelemetry={executionTelemetry}
                pitcherAbilityTier={pitcherAbilityTier}
                effectiveCommand={effectiveCommand}
                realizedLocation={realizedLocation}
                selectedPitchAnimation={selectedPitchAnimation}
              />
            </View>
          </View>
        </Animated.View>
      )}

      {/* Plate Matchup Overlay — hidden until QuickPlayerInfo & MatchupWinner are implemented */}
      {SHOW_PLATE_MATCHUP_OVERLAY &&
        currentBatter &&
        cameraMode === 'PITCH' &&
        !isBattedBallCameraActive &&
        !gameState?.game_over && (
        <View
          style={[
            styles.plateMatchupOverlay,
            {
              top: computePlateMatchupTop(strikeZoneTop),
            },
          ]}
          pointerEvents="none"
        >
          <PlateMatchupOverlay gameState={gameState} />
        </View>
      )}

      {/* Pitch Selector — stacked vertically beside the strike zone */}
      {currentPitcher &&
        !isPitchExecutionActive &&
        showSidePitchSelector &&
        cameraMode === 'PITCH' &&
        !isBattedBallCameraActive &&
        !battingMode && (
        <Animated.View
          style={[
            styles.pitchSelectorSide,
            {
              top: sidePitchSelectorTop,
              left: sidePitchSelectorLayout.left,
              width: sidePitchSelectorWidth,
              minWidth: sidePitchSelectorWidth,
              maxWidth: sidePitchSelectorWidth,
              maxHeight: sidePitchSelectorMaxHeight,
              opacity: fieldHudAnim,
              ...(hudScale > 1
                ? {
                    transform: [{ scale: hudScale }],
                    transformOrigin: 'top left' as const,
                  }
                : null),
            },
          ]}
          pointerEvents={isPlayerCardModalOpen || isGameOver ? 'none' : 'auto'}
        >
          <PitchSelectorWidget
            layout="vertical"
            pitcher={currentPitcher}
            selectedPitchName={selectedPitchName}
            recommendedPitch={gameState?.strategy_intent?.recommended_pitch}
            onSelectPitchName={handleSelectPitchName}
            onThrowPitch={handleThrowPitch}
            isActionPending={isPitchExecutionActive}
            disabled={isGameOver}
            staminaPct={staminaPct}
            confidencePct={holisticConfidence}
            pitchEffectiveness={currentPitcherEffMap}
            pitchRatings={currentPitcherRatings}
            maxHeight={sidePitchSelectorMaxHeight}
            onViewModeChange={setPitchSelectorViewMode}
          />
        </Animated.View>
      )}

      {/* Pitcher stamina & confidence — bottom-left, side by side */}
      {currentPitcher && (
        <Animated.View
          pointerEvents={isPitchInfoHidden ? 'none' : 'box-none'}
          style={[
            styles.playerInfoBox,
            pitcherInfoPositionStyle,
            {
              bottom: Math.round(12 * hudScale),
              marginBottom: Math.round(30 * hudScale),
              width: playerInfoBarWidth,
              height: pitchInfoBarHeight,
              opacity: fieldHudAnim,
              transform: [
                {
                  translateX: pitcherInfoSlideAnim.interpolate({
                    inputRange: [0, 1],
                    outputRange: [0, pitcherInfoHiddenOffset],
                  }),
                },
                ...(hudScale > 1 ? [{ scale: hudScale }] : []),
              ],
              transformOrigin:
                pitcherInfoSide === 'left' ? 'bottom left' : 'bottom right',
            },
          ]}
        >
          <View
            pointerEvents={showPitchInfo ? 'auto' : 'none'}
            style={styles.playerInfoContent}
          >
            {showPitchInfo ? (
              <Text style={styles.playerInfoName} numberOfLines={1}>
                {currentPitcher.name}
              </Text>
            ) : null}
            {showPitchInfo ? (
              <ScrollView
                style={styles.playerInfoScroll}
                contentContainerStyle={styles.playerInfoScrollContent}
                showsVerticalScrollIndicator={false}
                nestedScrollEnabled
              >
                <PitchInfoPanel rows={pitchInfoRows} />
              </ScrollView>
            ) : (
              <PitcherMetersSection
                pitcherName={currentPitcher.name}
                staminaPct={staminaPct}
                confidencePct={holisticConfidence}
                layout="horizontal"
              />
            )}
          </View>
          <TouchableOpacity
            onPress={() => setShowPitchInfo((shown) => !shown)}
            activeOpacity={0.75}
            style={[
              styles.pitchMetersInfoButton,
              showPitchInfo && styles.pitchMetersInfoButtonActive,
            ]}
            accessibilityRole="button"
            accessibilityLabel={showPitchInfo ? 'Hide pitch info' : 'Show pitch info'}
            accessibilityState={{ expanded: showPitchInfo }}
          >
            <Text style={styles.pitchMetersInfoButtonText}>
              {showPitchInfo ? '×' : 'i'}
            </Text>
          </TouchableOpacity>
          <TouchableOpacity
            onPress={() => setIsPitchInfoCollapsed(true)}
            activeOpacity={0.75}
            style={[
              styles.pitchMetersInfoButton,
              styles.pitchMetersCollapseButton,
            ]}
            accessibilityRole="button"
            accessibilityLabel="Collapse pitcher info box"
          >
            <Text style={styles.pitchMetersCollapseButtonText}>
              {pitcherInfoSide === 'left' ? '‹' : '›'}
            </Text>
          </TouchableOpacity>
        </Animated.View>
      )}

      {currentPitcher &&
        isPitchInfoCollapsed &&
        !isPitchExecutionActive && (
        <TouchableOpacity
          onPress={() => setIsPitchInfoCollapsed(false)}
          activeOpacity={0.8}
          style={[
            styles.playerInfoTab,
            pitcherInfoSide === 'left'
              ? styles.playerInfoTabLeft
              : styles.playerInfoTabRight,
            hudScale > 1 && {
              bottom: Math.round(12 * hudScale),
              marginBottom: Math.round(30 * hudScale),
              transform: [{ scale: hudScale }],
              transformOrigin:
                pitcherInfoSide === 'left' ? 'bottom left' : 'bottom right',
            },
          ]}
          accessibilityRole="button"
          accessibilityLabel="Expand pitcher info box"
        >
          <Image
            source={PITCH_INFO_ICON}
            style={styles.playerInfoTabIcon}
            resizeMode="contain"
          />
          <Text style={styles.playerInfoTabText}>
            {pitcherInfoSide === 'left' ? '›' : '‹'}
          </Text>
        </TouchableOpacity>
      )}

      {currentBatter && (
        <Animated.View
          pointerEvents={isBatterInfoHidden ? 'none' : 'box-none'}
          style={[
            styles.playerInfoBox,
            batterInfoPositionStyle,
            {
              bottom: Math.round(12 * hudScale),
              marginBottom: Math.round(30 * hudScale),
              width: playerInfoBarWidth,
              height: batterInfoBarHeight,
              opacity: fieldHudAnim,
              transform: [
                {
                  translateX: batterInfoSlideAnim.interpolate({
                    inputRange: [0, 1],
                    outputRange: [0, batterInfoHiddenOffset],
                  }),
                },
                ...(hudScale > 1 ? [{ scale: hudScale }] : []),
              ],
              transformOrigin:
                batterInfoSide === 'left' ? 'bottom left' : 'bottom right',
            },
          ]}
        >
          <View
            pointerEvents={showBatterInfo ? 'auto' : 'none'}
            style={styles.playerInfoContent}
          >
            {showBatterInfo ? (
              <Text style={styles.playerInfoName} numberOfLines={1}>
                {currentBatter.name}
              </Text>
            ) : null}
            {showBatterInfo ? (
              <ScrollView
                style={styles.playerInfoScroll}
                contentContainerStyle={styles.playerInfoScrollContent}
                showsVerticalScrollIndicator={false}
                nestedScrollEnabled
              >
                <BatterInfoPanel batter={currentBatter} />
              </ScrollView>
            ) : (
              <BatterMetersSection batter={currentBatter} />
            )}
          </View>
          <TouchableOpacity
            onPress={() => setShowBatterInfo((shown) => !shown)}
            activeOpacity={0.75}
            style={[
              styles.pitchMetersInfoButton,
              showBatterInfo && styles.pitchMetersInfoButtonActive,
            ]}
            accessibilityRole="button"
            accessibilityLabel={showBatterInfo ? 'Hide batter info' : 'Show batter info'}
            accessibilityState={{ expanded: showBatterInfo }}
          >
            <Text style={styles.pitchMetersInfoButtonText}>
              {showBatterInfo ? '×' : 'i'}
            </Text>
          </TouchableOpacity>
          <TouchableOpacity
            onPress={() => setIsBatterInfoCollapsed(true)}
            activeOpacity={0.75}
            style={[
              styles.pitchMetersInfoButton,
              styles.pitchMetersCollapseButton,
            ]}
            accessibilityRole="button"
            accessibilityLabel="Collapse batter info box"
          >
            <Text style={styles.pitchMetersCollapseButtonText}>
              {batterInfoSide === 'left' ? '‹' : '›'}
            </Text>
          </TouchableOpacity>
        </Animated.View>
      )}

      {currentBatter &&
        isBatterInfoCollapsed &&
        !isPitchExecutionActive && (
        <TouchableOpacity
          onPress={() => setIsBatterInfoCollapsed(false)}
          activeOpacity={0.8}
          style={[
            styles.playerInfoTab,
            batterInfoSide === 'left'
              ? styles.playerInfoTabLeft
              : styles.playerInfoTabRight,
            hudScale > 1 && {
              bottom: Math.round(12 * hudScale),
              marginBottom: Math.round(30 * hudScale),
              transform: [{ scale: hudScale }],
              transformOrigin:
                batterInfoSide === 'left' ? 'bottom left' : 'bottom right',
            },
          ]}
          accessibilityRole="button"
          accessibilityLabel="Expand batter info box"
        >
          <Image
            source={BATTER_INFO_ICON}
            style={styles.playerInfoTabIcon}
            resizeMode="contain"
          />
          <Text style={styles.playerInfoTabText}>
            {batterInfoSide === 'left' ? '›' : '‹'}
          </Text>
        </TouchableOpacity>
      )}

      <BattingDrillHud />

      <SwingMeterWidget
        chargeRef={battingChargeRef}
        visible={
          battingMode &&
          pitchPhase === 'IN_FLIGHT' &&
          cameraMode === 'PITCH' &&
          !isBattedBallCameraActive
        }
      />
        </>
      )}

      {/* Lineup Dialog */}
      <LineupDialogWidget
        lineups={lineups}
        visible={isLineupDialogOpen}
        onSwapLineup={swapLineup}
        onDismiss={() => setLineupDialogOpen(false)}
      />

      {/* Rotation & Bullpen Dialog */}
      <RotationBullpenDialogWidget
        rotations={rotations}
        visible={isRotationDialogOpen}
        onSwapRotation={swapRotation}
        onDismiss={() => setRotationDialogOpen(false)}
      />

      {/* Settings Menu */}
      <SettingsMenuModal />

      {/* Team & Matchup Selection Dialog */}
      <TeamSelectionModal />

      {/* Center-Screen Player Card Modal */}
      <PlayerCardModal />

      {/* Batting Practice drill playlist setup */}
      <BattingDrillModal />

      {/* AI Strategy & Pitch Decider page */}
      <StrategyMenuModal />

      {/* Pitch-by-Pitch Feed page */}
      <PitchFeedModal />

      {/* Pitch Trajectory (3D) page */}
      <PitchTrajectoryModal />

      {/* Plug-and-play hit debugger for camera and flight testing (dev/debug-flagged only) */}
      {SHOW_DEBUG_TOOLS && !isSettingsMenuOpen && (
        <HitTestLauncher
          onLaunchBattedBall={handleLaunchDebugBattedBall}
          onSetCameraMode={handleSetDebugCameraMode}
          onSetCameraHold={handleSetDebugCameraHold}
          onReset={handleResetDebugHit}
          hudScale={hudScale}
        />
      )}
    </View>
  );
}

// ─── Styles ──────────────────────────────────────────────────────────────────

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: Colors.bgDeep },
  safeArea: { flex: 1, backgroundColor: 'transparent' },
  loadingContainer: { flex: 1, backgroundColor: Colors.bgDeep, alignItems: 'center', justifyContent: 'center', gap: 16 },
  loadingText: { color: Colors.textSecondary, fontSize: 14 },
  disconnectedTitle: { color: '#FF8A80', fontSize: 18, fontWeight: '800' },
  disconnectedSubtitle: { color: Colors.textSecondary, fontSize: 13, textAlign: 'center', maxWidth: 320 },
  reconnectBtn: {
    backgroundColor: Colors.green,
    paddingHorizontal: 16,
    paddingVertical: 10,
    borderRadius: 8,
    marginTop: 8,
  },
  reconnectBtnText: { color: '#000', fontSize: 13, fontWeight: '800' },
  scroll: { flex: 1 },
  scrollContent: { padding: 12, gap: 12 },
  bottomPad: { height: 12 },
  strikeZoneOverlay: {
    position: 'absolute',
    left: 0,
    right: 0,
    alignItems: 'center',
    pointerEvents: 'box-none',
  },
  strikeZoneScaleBox: {
    alignItems: 'center',
  },
  plateMatchupOverlay: {
    position: 'absolute',
    left: 0,
    right: 0,
    alignItems: 'center',
    zIndex: 15,
    pointerEvents: 'none',
  },
  pitchFooter: { paddingHorizontal: 12, paddingBottom: 8 },
  pitchSelectorSide: {
    position: 'absolute',
    zIndex: 10,
  },
  playerInfoBox: {
    position: 'absolute',
    bottom: 12,
    marginBottom: 30,
    zIndex: 14,
    backgroundColor: '#16181D',
    borderRadius: 8,
    borderWidth: 1,
    borderColor: '#2B2F38',
    paddingHorizontal: 16,
    paddingVertical: 10,
    justifyContent: 'flex-start',
    boxShadow: '0px 3px 5px rgba(0,0,0,0.35)',
    elevation: 6,
  },
  playerInfoBoxLeft: {
    left: 12,
  },
  playerInfoBoxRight: {
    right: 12,
  },
  playerInfoContent: {
    width: '100%',
    flex: 1,
    gap: 12,
  },
  playerInfoScroll: {
    flex: 1,
  },
  playerInfoScrollContent: {
    paddingBottom: 4,
  },
  playerInfoName: {
    color: '#FFFFFF',
    fontSize: 16,
    fontWeight: '800',
    letterSpacing: 0.4,
    paddingRight: 66,
  },
  pitchMetersInfoButton: {
    position: 'absolute',
    top: 10,
    right: 10,
    width: 24,
    height: 24,
    borderRadius: 12,
    borderWidth: 1,
    borderColor: 'rgba(255, 255, 255, 0.28)',
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: 'rgba(255, 255, 255, 0.05)',
  },
  pitchMetersInfoButtonActive: {
    borderColor: '#67E8F9',
    backgroundColor: 'rgba(103, 232, 249, 0.16)',
  },
  pitchMetersInfoButtonText: {
    fontSize: 12,
    fontWeight: '900',
    color: Colors.textPrimary,
    lineHeight: 14,
  },
  pitchMetersCollapseButton: {
    right: 38,
  },
  pitchMetersCollapseButtonText: {
    fontSize: 16,
    fontWeight: '900',
    color: Colors.textPrimary,
    lineHeight: 16,
  },
  playerInfoTab: {
    position: 'absolute',
    bottom: 12,
    marginBottom: 30,
    zIndex: 14,
    width: 72,
    height: 100,
    backgroundColor: '#16181D',
    borderWidth: 1,
    borderColor: '#2B2F38',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 4,
    paddingHorizontal: 8,
    paddingVertical: 8,
    boxShadow: '0px 3px 5px rgba(0,0,0,0.35)',
    elevation: 6,
  },
  playerInfoTabLeft: {
    left: 0,
    borderLeftWidth: 0,
    borderTopRightRadius: 14,
    borderBottomRightRadius: 14,
  },
  playerInfoTabRight: {
    right: 0,
    borderRightWidth: 0,
    borderTopLeftRadius: 14,
    borderBottomLeftRadius: 14,
  },
  playerInfoTabIcon: {
    width: 56,
    height: 56,
  },
  playerInfoTabText: {
    fontSize: 22,
    fontWeight: '900',
    color: Colors.textPrimary,
    lineHeight: 22,
  },
  reactionOverlay: {
    position: 'absolute',
    left: 0,
    right: 0,
    top: '48%',
    alignItems: 'center',
  },
  reactionText: {
    fontSize: 34,
    fontWeight: '900',
    letterSpacing: 4,
    textShadowColor: 'rgba(0, 0, 0, 0.8)',
    textShadowOffset: { width: 0, height: 2 },
    textShadowRadius: 6,
  },
  reactionSwing: { color: Colors.amber },
  reactionTake: { color: Colors.blueSky },
  flightOverlay: {
    position: 'absolute',
    left: 0,
    right: 0,
    top: '42%',
    alignItems: 'center',
  },
  flightText: {
    fontSize: 11,
    fontWeight: '900',
    letterSpacing: 2,
    color: Colors.textSecondary,
    backgroundColor: 'rgba(0, 0, 0, 0.35)',
    paddingHorizontal: 10,
    paddingVertical: 4,
    borderRadius: 4,
    overflow: 'hidden',
  },
});
