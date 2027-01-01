import React, { useEffect, useRef, useState, useCallback, useMemo } from 'react';
import {
  View,
  Text,
  TouchableOpacity,
  ScrollView,
  Animated,
  Easing,
  Platform,
  StyleSheet,
  type LayoutChangeEvent,
} from 'react-native';

/** Default font-size multiplier for pitch buttons/chips (+33%). */
const PITCH_BUTTON_FONT_SCALE = 1.33;

/** Native driver isn't available on react-native-web. */
const USE_NATIVE_DRIVER = Platform.OS !== 'web';
import type {
  PitchArsenalItem,
  PitcherInfo,
  TimingTier,
} from '../../types/api';
import { Colors } from '../../theme/colors';
import { PITCH_NAME_FONT } from '../../theme/fonts';
import { BaseballSpinIcon } from '../common/BaseballSpinIcon';
import { PitchStarRating } from '../common/PitchStarRating';
import {
  formatShortPitchName,
  type PitchInfoRow,
  HOLD_TO_SELECT_MS,
  INITIAL_PITCH_SELECTION_STATE,
  armPitchSelection,
  armAndBeginPitchHold,
  cancelPitchHold,
  canConfirmPitchHold,
  completePitchHold,
  isPitchHoldComplete,
  resetPitchSelection,
  type PitchSelectionState,
} from './pitchSelectorState';
import { PitchTimingControl } from './PitchTimingControl';
import { resolveSelectedPitchEffectiveness } from './pitchTimingUi';
import {
  getPitchStarTierStyle,
  resolvePitchRatingState,
  starQuartersToEffectiveness,
  starQuartersToStars,
  type PitchRatingState,
} from '../../services/pitchRatingModel';
import {
  resolveInitialWidgetViewMode,
  resolveUpdatedWidgetViewMode,
  canSwitchOrSelectPitch,
  shouldResetToChipsOnPitchComplete,
  type WidgetViewMode,
} from './pitchSelectorState';

export {
  resolveInitialWidgetViewMode,
  resolveUpdatedWidgetViewMode,
  canSwitchOrSelectPitch,
  shouldResetToChipsOnPitchComplete,
  type WidgetViewMode,
};


interface PitchSelectorWidgetProps {
  pitcher: PitcherInfo;
  selectedPitchName: string;
  recommendedPitch?: string;
  onSelectPitchName: (name: string) => void;
  onThrowPitch: (timingTier: TimingTier, timingLabel: string) => void;
  isActionPending?: boolean;
  disabled?: boolean;
  /** Horizontal footer layout (default) or a vertical side-panel stack. */
  layout?: 'horizontal' | 'vertical';
  /** Current pitcher stamina percentage (0 to 100, defaults to 100). */
  staminaPct?: number;
  /** Current confidence percentage for the selected pitch (0 to 100, defaults to 50). */
  confidencePct?: number;
  /** Individual confidence percentages for pitches in the arsenal. */
  pitchConfidences?: Record<string, number>;
  /** Current effectiveness percentage for the selected pitch (0 to 100). */
  effectivenessPct?: number;
  /** Individual effectiveness percentages for pitches in the arsenal. */
  pitchEffectiveness?: Record<string, number>;
  /** Persistent star rating state per pitch name. */
  pitchRatings?: Record<string, PitchRatingState>;
  /** Maximum height allowed for the vertical side selector; content condenses to fit. */
  maxHeight?: number;
  /** Reports the current chips/throw view so the field can show the pre-pitch recommendation marker. */
  onViewModeChange?: (mode: WidgetViewMode) => void;
}

function getStaminaColor(pct: number): string {
  if (pct > 60) return '#10B981'; // Green
  if (pct > 30) return '#F59E0B'; // Amber
  return '#EF4444'; // Red
}

function getConfidenceColor(pct: number): string {
  if (pct >= 65) return '#00E5FF'; // Electric Cyan
  if (pct >= 45) return '#3B82F6'; // Royal Blue
  if (pct >= 25) return '#F59E0B'; // Amber
  return '#EF4444'; // Red
}

interface PitcherMetersSectionProps {
  pitcherName?: string;
  staminaPct: number;
  confidencePct: number;
  layout?: 'horizontal' | 'vertical';
}

export function PitcherMetersSection({
  pitcherName,
  staminaPct,
  confidencePct,
  layout = 'horizontal',
}: PitcherMetersSectionProps) {
  const isVertical = layout === 'vertical';
  const clampedStamina = Math.max(0, Math.min(100, staminaPct));
  const clampedConfidence = Math.max(0, Math.min(100, confidencePct));
  const staminaColor = getStaminaColor(clampedStamina);
  const confidenceColor = getConfidenceColor(clampedConfidence);

  return (
    <View style={styles.metersSection}>
      {pitcherName ? (
        <Text style={styles.metersPitcherName} numberOfLines={1}>
          {pitcherName}
        </Text>
      ) : null}
      <View style={isVertical ? styles.metersColumn : styles.metersRow}>
      {/* Stamina Meter */}
      <View
        style={[styles.meterContainer, !isVertical && styles.meterContainerRow]}
        accessibilityRole="progressbar"
        accessibilityLabel="Pitcher stamina"
        accessibilityValue={{ min: 0, max: 100, now: Math.round(clampedStamina) }}
      >
        <View style={styles.meterLabelRow}>
          <Text style={styles.meterTitle}>STAMINA</Text>
          <Text style={[styles.meterValue, { color: staminaColor }]}>
            {Math.round(clampedStamina)}%
          </Text>
        </View>
        <View style={styles.meterTrack}>
          <View
            style={[
              styles.meterFill,
              { width: `${clampedStamina}%`, backgroundColor: staminaColor },
            ]}
          />
        </View>
      </View>

      {/* Confidence Meter (Mental) */}
      <View
        style={[styles.meterContainer, !isVertical && styles.meterContainerRow]}
        accessibilityRole="progressbar"
        accessibilityLabel="Pitcher confidence"
        accessibilityValue={{ min: 0, max: 100, now: Math.round(clampedConfidence) }}
      >
        <View style={styles.meterLabelRow}>
          <Text style={styles.meterTitle} numberOfLines={1}>
            CONFIDENCE
          </Text>
          <Text style={[styles.meterValue, { color: confidenceColor }]}>
            {Math.round(clampedConfidence)}%
          </Text>
        </View>
        <View style={styles.meterTrack}>
          <View
            style={[
              styles.meterFill,
              { width: `${clampedConfidence}%`, backgroundColor: confidenceColor },
            ]}
          />
        </View>
      </View>
      </View>
    </View>
  );
}

/**
 * PitchSelectorWidget — Standalone container for selecting and throwing a pitch.
 * Placed directly above or beside the Strike Zone Grid.
 *
 * Hosts the arsenal chips, dedicated press-and-release THROW button,
 * and the pitch info panel.
 */
function PitchSelectorWidgetComponent({
  pitcher,
  selectedPitchName,
  recommendedPitch,
  onSelectPitchName,
  onThrowPitch,
  isActionPending = false,
  disabled = false,
  layout = 'horizontal',
  staminaPct = 100,
  confidencePct = 50,
  pitchConfidences,
  effectivenessPct,
  pitchEffectiveness,
  pitchRatings,
  maxHeight,
  onViewModeChange,
}: PitchSelectorWidgetProps) {
  const isVertical = layout === 'vertical';
  const verticalContainerMaxHeight =
    isVertical && maxHeight != null && Number.isFinite(maxHeight)
      ? Math.max(0, Math.floor(maxHeight))
      : undefined;
  const verticalContentMaxHeight =
    verticalContainerMaxHeight != null
      ? Math.max(0, verticalContainerMaxHeight - 20)
      : undefined;

  const pitchNames = useMemo(
    () => (pitcher.arsenal ?? []).map((p) => p.name),
    [pitcher.arsenal],
  );
  const [viewMode, setViewMode] = useState<WidgetViewMode>(() =>
    resolveInitialWidgetViewMode(selectedPitchName, pitchNames)
  );
  const [selection, setSelection] = useState<PitchSelectionState>(
    INITIAL_PITCH_SELECTION_STATE,
  );
  const [holdProgress, setHoldProgress] = useState(0);
  const [verticalContentHeight, setVerticalContentHeight] = useState(0);
  const handleVerticalContentLayout = useCallback((event: LayoutChangeEvent) => {
    const nextHeight = event.nativeEvent.layout.height;
    setVerticalContentHeight((prev) =>
      Math.abs(prev - nextHeight) < 0.5 ? prev : nextHeight,
    );
  }, []);
  const verticalContentScale =
    verticalContentMaxHeight != null &&
    verticalContentMaxHeight > 0 &&
    verticalContentHeight > verticalContentMaxHeight
      ? verticalContentMaxHeight / verticalContentHeight
      : 1;
  const verticalFrameHeight =
    verticalContentMaxHeight != null && verticalContentHeight > 0
      ? Math.min(verticalContentHeight, verticalContentMaxHeight)
      : undefined;

  useEffect(() => {
    onViewModeChange?.(viewMode);
  }, [viewMode, onViewModeChange]);

  const isMountedRef = useRef(true);
  const isTransitioningRef = useRef(false);
  const fadeAnim = useRef(new Animated.Value(1)).current;
  const prevActionPendingRef = useRef(isActionPending);
  const selectionRef = useRef<PitchSelectionState>(
    INITIAL_PITCH_SELECTION_STATE,
  );
  const holdRafRef = useRef<number | null>(null);
  const holdStartTimeRef = useRef<number | null>(null);
  const holdTokenRef = useRef(0);
  const suppressClickRef = useRef<string | null>(null);

  const clearHoldTimer = useCallback(() => {
    if (holdRafRef.current != null) {
      cancelAnimationFrame(holdRafRef.current);
      holdRafRef.current = null;
    }
    holdStartTimeRef.current = null;
    if (isMountedRef.current) {
      setHoldProgress(0);
    }
  }, []);

  const resetSelectionState = useCallback(() => {
    clearHoldTimer();
    holdTokenRef.current += 1;
    suppressClickRef.current = null;
    const next = resetPitchSelection();
    selectionRef.current = next;
    if (isMountedRef.current) {
      setSelection(next);
    }
  }, [clearHoldTimer]);

  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
      if (holdRafRef.current != null) {
        cancelAnimationFrame(holdRafRef.current);
        holdRafRef.current = null;
      }
      holdStartTimeRef.current = null;
      holdTokenRef.current += 1;
      suppressClickRef.current = null;
      fadeAnim.stopAnimation();
    };
  }, [fadeAnim]);

  useEffect(() => {
    resetSelectionState();
  }, [pitcher.id, resetSelectionState]);

  useEffect(() => {
    if (viewMode === 'timing') {
      suppressClickRef.current = null;
    }
  }, [viewMode]);

  useEffect(() => {
    if (shouldResetToChipsOnPitchComplete(prevActionPendingRef.current, isActionPending)) {
      setViewMode('chips');
      resetSelectionState();
      fadeAnim.setValue(1);
      isTransitioningRef.current = false;
    }
    prevActionPendingRef.current = isActionPending;
  }, [isActionPending, fadeAnim, resetSelectionState]);

  useEffect(() => {
    if (disabled || isActionPending) {
      resetSelectionState();
    }
  }, [disabled, isActionPending, resetSelectionState]);

  useEffect(() => {
    const current = selectionRef.current;
    if (!current.armedPitchName) return;
    if (
      !pitchNames.includes(current.armedPitchName) ||
      selectedPitchName !== current.armedPitchName
    ) {
      resetSelectionState();
    }
  }, [pitchNames, selectedPitchName, resetSelectionState]);

  const switchView = useCallback(
    (nextMode: WidgetViewMode) => {
      if (viewMode === nextMode || isTransitioningRef.current || !isMountedRef.current) return;
      isTransitioningRef.current = true;
      Animated.timing(fadeAnim, {
        toValue: 0,
        duration: 90,
        easing: Easing.out(Easing.quad),
        useNativeDriver: USE_NATIVE_DRIVER,
      }).start(({ finished }) => {
        if (!isMountedRef.current) return;
        if (finished) {
          setViewMode(nextMode);
          Animated.timing(fadeAnim, {
            toValue: 1,
            duration: 120,
            easing: Easing.out(Easing.cubic),
            useNativeDriver: USE_NATIVE_DRIVER,
          }).start(() => {
            if (isMountedRef.current) {
              isTransitioningRef.current = false;
            }
          });
        } else {
          fadeAnim.setValue(1);
          isTransitioningRef.current = false;
        }
      });
    },
    [viewMode, fadeAnim],
  );

  useEffect(() => {
    const nextMode = resolveUpdatedWidgetViewMode(viewMode, selectedPitchName, pitchNames);
    if (nextMode !== viewMode) {
      switchView(nextMode);
    }
  }, [selectedPitchName, pitchNames, viewMode, switchView]);

  const pitcherControl = pitcher.control ?? 75;
  const resolvedPitchRatings = useMemo(() => {
    const map: Record<string, PitchRatingState> = {};
    for (const item of pitcher.arsenal ?? []) {
      map[item.name] = resolvePitchRatingState(
        item,
        pitchRatings?.[item.name],
        pitcherControl,
      );
    }
    return map;
  }, [pitcher.arsenal, pitchRatings, pitcherControl]);
  const resolvedEffectivenessMap = useMemo(() => {
    const map: Record<string, number> = {};
    for (const [name, rating] of Object.entries(resolvedPitchRatings)) {
      map[name] = starQuartersToEffectiveness(rating.starQuarters);
    }
    return map;
  }, [resolvedPitchRatings]);
  const selectedPitchEffectiveness =
    resolvedEffectivenessMap[selectedPitchName] ??
    resolveSelectedPitchEffectiveness(pitcher, selectedPitchName, pitchEffectiveness);

  const confirmHold = useCallback(
    (name: string, token: number) => {
      const current = selectionRef.current;
      if (
        !isMountedRef.current ||
        token !== holdTokenRef.current ||
        !canConfirmPitchHold(current, name)
      ) {
        return;
      }
      if (holdRafRef.current != null) {
        cancelAnimationFrame(holdRafRef.current);
        holdRafRef.current = null;
      }
      holdStartTimeRef.current = null;
      holdTokenRef.current += 1;
      suppressClickRef.current = name;
      const next = completePitchHold(current, name);
      selectionRef.current = next;
      setSelection(next);
      setHoldProgress(0);
      switchView('timing');
    },
    [switchView],
  );

  const handleClickPitch = useCallback(
    (name: string) => {
      if (!canSwitchOrSelectPitch(disabled, isActionPending)) return;
      if (suppressClickRef.current === name) {
        suppressClickRef.current = null;
        return;
      }
      if (selectionRef.current.stage === 'confirming') return;
      clearHoldTimer();
      holdTokenRef.current += 1;
      onSelectPitchName(name);
      const next = armPitchSelection(selectionRef.current, name);
      selectionRef.current = next;
      setSelection(next);
    },
    [disabled, isActionPending, clearHoldTimer, onSelectPitchName],
  );

  const handleHoldStart = useCallback(
    (name: string) => {
      if (!canSwitchOrSelectPitch(disabled, isActionPending)) return;
      const current = selectionRef.current;
      if (current.stage === 'confirming' && current.armedPitchName === name) {
        return;
      }
      clearHoldTimer();
      suppressClickRef.current = null;
      holdTokenRef.current += 1;
      if (selectedPitchName !== name) {
        onSelectPitchName(name);
      }
      const next = armAndBeginPitchHold(current, name);
      if (next.stage === 'idle') return;
      selectionRef.current = next;
      setSelection(next);

      const token = holdTokenRef.current + 1;
      holdTokenRef.current = token;
      holdStartTimeRef.current = performance.now();
      setHoldProgress(0);

      const loop = () => {
        if (!isMountedRef.current || token !== holdTokenRef.current) return;
        const start = holdStartTimeRef.current;
        if (start == null) return;
        const elapsed = performance.now() - start;
        if (isPitchHoldComplete(elapsed)) {
          holdRafRef.current = null;
          holdStartTimeRef.current = null;
          setHoldProgress(1);
          confirmHold(name, token);
          return;
        }
        setHoldProgress(
          Math.max(0, Math.min(1, elapsed / HOLD_TO_SELECT_MS)),
        );
        holdRafRef.current = requestAnimationFrame(loop);
      };
      holdRafRef.current = requestAnimationFrame(loop);
    },
    [
      disabled,
      isActionPending,
      selectedPitchName,
      clearHoldTimer,
      onSelectPitchName,
      confirmHold,
    ],
  );

  const handleHoldEnd = useCallback(
    (name: string) => {
      const current = selectionRef.current;
      if (
        current.stage !== 'confirming' ||
        current.armedPitchName !== name
      ) {
        return;
      }
      const start = holdStartTimeRef.current;
      if (start == null) return;
      const elapsed = performance.now() - start;
      if (isPitchHoldComplete(elapsed)) {
        if (holdRafRef.current != null) {
          cancelAnimationFrame(holdRafRef.current);
          holdRafRef.current = null;
        }
        holdStartTimeRef.current = null;
        confirmHold(name, holdTokenRef.current);
        return;
      }
      if (holdRafRef.current != null) {
        cancelAnimationFrame(holdRafRef.current);
        holdRafRef.current = null;
      }
      holdStartTimeRef.current = null;
      holdTokenRef.current += 1;
      const next = cancelPitchHold(current, name);
      selectionRef.current = next;
      setSelection(next);
      setHoldProgress(0);
    },
    [confirmHold],
  );

  const handleChangePitch = useCallback(() => {
    suppressClickRef.current = null;
    switchView('chips');
  }, [switchView]);

  const chips = useMemo(() => {
    return (pitcher.arsenal ?? []).map((item) => {
      const rating =
        resolvedPitchRatings[item.name] ??
        resolvePitchRatingState(item, undefined, pitcherControl);
      const isArmed =
        selection.stage !== 'idle' && selection.armedPitchName === item.name;
      const isConfirming =
        selection.stage === 'confirming' &&
        selection.armedPitchName === item.name;
      return (
        <ArsenalChip
          key={item.name}
          item={item}
          rating={rating}
          layout={layout}
          isSelected={item.name === selectedPitchName}
          isRecommended={item.name === recommendedPitch}
          disabled={isActionPending || disabled}
          showHoldMessage={
            selection.stage !== 'idle' && selection.armedPitchName === item.name
          }
          isConfirming={isConfirming}
          holdProgress={isArmed ? holdProgress : 0}
          onPressIn={() => handleHoldStart(item.name)}
          onPressOut={() => handleHoldEnd(item.name)}
          onPress={() => handleClickPitch(item.name)}
        />
      );
    });
  }, [
    pitcher.arsenal,
    resolvedPitchRatings,
    layout,
    selectedPitchName,
    recommendedPitch,
    isActionPending,
    disabled,
    selection,
    holdProgress,
    handleHoldStart,
    handleHoldEnd,
    handleClickPitch,
    pitcherControl,
  ]);

  // During pitch execution (isActionPending is true), hide the widget completely.
  if (isActionPending) {
    return null;
  }

  const widgetContent = (
    <Animated.View
      style={[
        styles.viewTransitionContainer,
        {
          opacity: fadeAnim,
          transform: [
            {
              scale: fadeAnim.interpolate({
                inputRange: [0, 1],
                outputRange: [0.98, 1],
              }),
            },
          ],
        },
      ]}
    >
      {viewMode === 'timing' ? (
        <PitchTimingControl
          selectedPitchName={selectedPitchName}
          disabled={disabled}
          isActionPending={isActionPending}
          pitchEffectiveness={selectedPitchEffectiveness}
          layout={layout}
          onChangePitch={handleChangePitch}
          onThrowPitch={onThrowPitch}
        />
      ) : isVertical ? (
        <View style={styles.chipsViewColumn}>
          <View style={styles.arsenalColumn}>{chips}</View>
        </View>
      ) : (
        <View style={styles.chipsViewRow}>
          <ScrollView
            horizontal
            showsHorizontalScrollIndicator={false}
            contentContainerStyle={styles.arsenalRow}
          >
            {chips}
          </ScrollView>
        </View>
      )}
    </Animated.View>
  );

  return (
    <View
      style={[
        styles.container,
        isVertical && styles.containerVertical,
        verticalContainerMaxHeight != null
          ? { maxHeight: verticalContainerMaxHeight }
          : null,
      ]}
    >
      {verticalContainerMaxHeight != null ? (
        <View
          style={[
            styles.verticalFitFrame,
            verticalFrameHeight != null ? { height: verticalFrameHeight } : null,
          ]}
        >
          <View
            onLayout={handleVerticalContentLayout}
            style={[
              styles.verticalFitContent,
              verticalContentScale !== 1
                ? {
                    transform: [{ scale: verticalContentScale }],
                    transformOrigin: 'top center',
                  }
                : null,
            ]}
          >
            {widgetContent}
          </View>
        </View>
      ) : (
        widgetContent
      )}
    </View>
  );
}

export const PitchSelectorWidget = React.memo(
  PitchSelectorWidgetComponent,
  (prev, next) => {
    return (
      prev.pitcher?.id === next.pitcher?.id &&
      prev.pitcher?.arsenal === next.pitcher?.arsenal &&
      prev.selectedPitchName === next.selectedPitchName &&
      prev.recommendedPitch === next.recommendedPitch &&
      prev.isActionPending === next.isActionPending &&
      prev.disabled === next.disabled &&
      prev.layout === next.layout &&
      prev.staminaPct === next.staminaPct &&
      prev.confidencePct === next.confidencePct &&
      prev.pitchConfidences === next.pitchConfidences &&
      prev.effectivenessPct === next.effectivenessPct &&
      prev.pitchEffectiveness === next.pitchEffectiveness &&
      prev.pitchRatings === next.pitchRatings &&
      prev.maxHeight === next.maxHeight &&
      prev.onViewModeChange === next.onViewModeChange &&
      prev.onSelectPitchName === next.onSelectPitchName &&
      prev.onThrowPitch === next.onThrowPitch
    );
  },
);

export function PitchInfoPanel({ rows }: { rows: PitchInfoRow[] }) {
  if (rows.length === 0) return null;
  return (
    <View style={styles.pitchInfoPanel} accessibilityLabel="Pitch info">
      <Text style={styles.pitchInfoTitle}>PITCH INFO</Text>
      {rows.map((row) => (
        <View key={row.name} style={styles.pitchInfoRow}>
          <View style={styles.pitchInfoRowHeader}>
            <BaseballSpinIcon
              animation={row.animation}
              size={18}
              fallback={<View style={styles.pitchInfoIconFallback} />}
            />
            <Text style={styles.pitchInfoName} numberOfLines={1}>
              {row.shortName}
            </Text>
            <PitchStarRating starQuarters={row.starQuarters} size={9} />
            <Text
              style={[
                styles.pitchInfoTier,
                { color: row.tierColor, borderColor: row.borderColor },
              ]}
              numberOfLines={1}
            >
              {row.tier}
            </Text>
          </View>
          <Text style={styles.pitchInfoMeta} numberOfLines={2}>
            VEL {row.velocityDisplay}
          </Text>
          <Text style={styles.pitchInfoMeta} numberOfLines={2}>
            BRK {row.breakDisplay}
          </Text>
        </View>
      ))}
    </View>
  );
}

// ─── Arsenal Chip ────────────────────────────────────────────────────────────

const ArsenalChip = React.memo(function ArsenalChip({
  item,
  rating,
  layout = 'horizontal',
  isSelected,
  isRecommended,
  disabled = false,
  showHoldMessage = false,
  isConfirming = false,
  holdProgress = 0,
  onPress,
  onPressIn,
  onPressOut,
}: {
  item: PitchArsenalItem;
  rating: PitchRatingState;
  layout?: 'horizontal' | 'vertical';
  isSelected: boolean;
  isRecommended?: boolean;
  disabled?: boolean;
  showHoldMessage?: boolean;
  isConfirming?: boolean;
  holdProgress?: number;
  onPress: () => void;
  onPressIn?: () => void;
  onPressOut?: () => void;
}) {
  const tierStyle = getPitchStarTierStyle(rating.starQuarters);
  const stars = starQuartersToStars(rating.starQuarters);
  const recommendedPulse = useRef(new Animated.Value(0)).current;

  useEffect(() => {
    if (!isRecommended) {
      recommendedPulse.stopAnimation();
      recommendedPulse.setValue(0);
      return;
    }
    recommendedPulse.setValue(0);
    const loop = Animated.loop(
      Animated.sequence([
        Animated.timing(recommendedPulse, {
          toValue: 1,
          duration: 900,
          easing: Easing.inOut(Easing.sin),
          useNativeDriver: USE_NATIVE_DRIVER,
        }),
        Animated.timing(recommendedPulse, {
          toValue: 0,
          duration: 900,
          easing: Easing.inOut(Easing.sin),
          useNativeDriver: USE_NATIVE_DRIVER,
        }),
      ]),
    );
    loop.start();
    return () => {
      loop.stop();
      recommendedPulse.stopAnimation();
    };
  }, [isRecommended, recommendedPulse]);

  const recommendedGlowOpacity = recommendedPulse.interpolate({
    inputRange: [0, 1],
    outputRange: [0.1, 0.38],
  });

  const clampedHoldProgress = Math.max(0, Math.min(1, holdProgress));
  const holdFillPercent = Math.round(clampedHoldProgress * 100);

  return (
    <TouchableOpacity
      onPress={onPress}
      onPressIn={onPressIn}
      onPressOut={onPressOut}
      disabled={disabled}
      activeOpacity={0.85}
      accessibilityRole="button"
      accessibilityLabel={`${item.name}, ${stars.toFixed(2)} out of 5 stars, ${tierStyle.tier}${isRecommended ? ', recommended' : ''}${showHoldMessage ? ', hold to select' : ''}${isConfirming ? ', confirming' : ''}`}
      accessibilityHint={showHoldMessage ? 'Press and hold to select this pitch' : undefined}
      accessibilityState={{ selected: isSelected, disabled, busy: isConfirming }}
      style={[
        styles.arsenalChip,
        layout === 'vertical' && styles.arsenalChipVertical,
        disabled && styles.arsenalChipDisabled,
        {
          backgroundColor: isSelected
            ? 'rgba(37, 99, 235, 0.22)'
            : 'rgba(148, 163, 184, 0.28)',
          borderColor: tierStyle.border,
          borderWidth: isSelected ? 3 : 2.5,
          ...(showHoldMessage ? { borderColor: '#60A5FA' } : {}),
        },
      ]}
    >
      {showHoldMessage && clampedHoldProgress > 0 && (
        <View
          pointerEvents="none"
          style={[
            styles.chipHoldFill,
            {
              width: `${holdFillPercent}%`,
              opacity: isConfirming ? 0.5 : 0.24,
            },
          ]}
        />
      )}
      {isRecommended && (
        <Animated.View
          pointerEvents="none"
          style={[
            styles.recommendedPulseOverlay,
            { opacity: recommendedGlowOpacity },
          ]}
        />
      )}

      {/* Pitch Name */}
      <View style={styles.chipNameVeloRow}>
        <Text
          style={[
            styles.arsenalName,
            {
              fontWeight: '600',
              color: isSelected ? '#FFF' : Colors.textPrimary,
            },
          ]}
          numberOfLines={1}
        >
          {formatShortPitchName(item.name)}
        </Text>
      </View>
      <View style={styles.chipStarsRow} pointerEvents="none">
        <PitchStarRating starQuarters={rating.starQuarters} size={13} />
      </View>
      <View style={styles.chipHoldMessageRow} pointerEvents="none">
        {showHoldMessage ? (
          <Text
            style={[
              styles.chipHoldMessage,
              isConfirming && styles.chipHoldMessageConfirming,
            ]}
            numberOfLines={1}
          >
            HOLD to select
          </Text>
        ) : null}
      </View>
    </TouchableOpacity>
  );
});

function formatVelocityRange(item: PitchArsenalItem): string {
  if (item.velocity_display) {
    return item.velocity_display;
  }
  if (item.velocity_min_mph != null && item.velocity_max_mph != null) {
    return `${item.velocity_min_mph}–${item.velocity_max_mph} mph`;
  }
  return `${item.velocity_mph} mph`;
}

const styles = StyleSheet.create({
  container: {
    backgroundColor: 'transparent',
    borderRadius: 12,
    padding: 14,
    gap: 10,
  },
  containerVertical: {
    padding: 10,
    gap: 8,
    backgroundColor: 'transparent',
  },
  pitchInfoPanel: {
    borderWidth: 1,
    borderColor: 'rgba(255, 255, 255, 0.14)',
    borderRadius: 8,
    backgroundColor: 'transparent',
    paddingHorizontal: 8,
    paddingVertical: 6,
    gap: 6,
  },
  pitchInfoTitle: {
    fontSize: 9.5,
    fontWeight: '800',
    letterSpacing: 0.8,
    color: Colors.textSecondary,
  },
  pitchInfoRow: {
    gap: 2,
  },
  pitchInfoRowHeader: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: 6,
  },
  pitchInfoIconFallback: {
    width: 18,
    height: 18,
    borderRadius: 9,
    borderWidth: 2,
    borderColor: Colors.textSecondary,
    flexShrink: 0,
  },
  pitchInfoName: {
    flex: 1,
    fontSize: 11.5,
    fontWeight: '800',
    color: Colors.textPrimary,
  },
  pitchInfoTier: {
    fontSize: 9,
    fontWeight: '900',
    letterSpacing: 0.4,
    borderWidth: 1,
    borderRadius: 3,
    paddingHorizontal: 5,
    paddingVertical: 1,
    backgroundColor: 'transparent',
  },
  pitchInfoMeta: {
    fontSize: 10,
    fontWeight: '600',
    color: Colors.textSecondary,
    fontVariant: ['tabular-nums'],
  },
  headerRow: {
    flexDirection: 'row',
    justifyContent: 'flex-end',
    alignItems: 'center',
  },
  sectionLabel: {
    fontSize: 10,
    fontWeight: '700',
    color: Colors.textSecondary,
    letterSpacing: 1.0,
    textTransform: 'uppercase',
  },
  headerHint: {
    fontSize: 9,
    fontWeight: '600',
    color: Colors.textMuted,
    letterSpacing: 0.5,
  },
  metersSection: {
    width: '100%',
    gap: 12,
  },
  metersPitcherName: {
    color: '#FFFFFF',
    fontSize: 16,
    fontWeight: '800',
    letterSpacing: 0.4,
    paddingRight: 66,
  },
  metersRow: {
    flexDirection: 'row',
    gap: 10,
  },
  metersColumn: {
    width: '100%',
    gap: 10,
  },
  meterContainer: {
    gap: 4,
  },
  meterContainerRow: {
    flex: 1,
  },
  meterLabelRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
  },
  meterTitle: {
    fontSize: 10.5,
    fontWeight: '700',
    color: Colors.textSecondary,
    letterSpacing: 0.6,
    textTransform: 'uppercase',
    flex: 1,
    marginRight: 6,
  },
  meterValue: {
    fontSize: 11.5,
    fontWeight: '800',
    fontVariant: ['tabular-nums'],
  },
  meterTrack: {
    height: 7,
    backgroundColor: 'rgba(255, 255, 255, 0.08)',
    borderRadius: 3,
    overflow: 'hidden',
    borderWidth: 0.5,
    borderColor: 'rgba(255, 255, 255, 0.1)',
  },
  meterFill: {
    height: '100%',
    borderRadius: 3,
  },
  arsenalRow: {
    flexDirection: 'row',
    gap: 10,
    paddingVertical: 2,
    flexGrow: 1,
  },
  horizontalSelectorRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 10,
  },
  throwButton: {
    position: 'relative',
    overflow: 'hidden',
    backgroundColor: 'rgba(37, 99, 235, 0.22)',
    borderWidth: 1.5,
    borderColor: '#3B82F6',
    borderRadius: 8,
    alignItems: 'center',
    justifyContent: 'center',
  },
  throwButtonHorizontal: {
    minWidth: 120,
    paddingHorizontal: 16,
    paddingVertical: 10,
    alignSelf: 'stretch',
  },
  throwButtonVertical: {
    width: '100%',
    paddingVertical: 12,
    marginTop: 4,
  },
  throwButtonDisabled: {
    opacity: 0.45,
    borderColor: Colors.borderSecondary,
    backgroundColor: 'rgba(255, 255, 255, 0.04)',
  },
  throwButtonFill: {
    position: 'absolute',
    top: 0,
    left: 0,
    bottom: 0,
    borderRadius: 6,
  },
  throwButtonContent: {
    alignItems: 'center',
    justifyContent: 'center',
    zIndex: 1,
  },
  throwButtonText: {
    fontSize: 13 * PITCH_BUTTON_FONT_SCALE,
    fontWeight: '900',
    color: '#FFF',
    letterSpacing: 1.0,
  },
  throwButtonSubtext: {
    fontSize: 9 * PITCH_BUTTON_FONT_SCALE,
    fontWeight: '700',
    color: Colors.textMuted,
    letterSpacing: 0.4,
    marginTop: 2,
  },
  arsenalColumn: {
    gap: 8,
  },
  verticalFitFrame: {
    width: '100%',
  },
  verticalFitContent: {
    width: '100%',
  },
  arsenalChip: {
    flex: 1,
    position: 'relative',
    overflow: 'hidden',
    borderRadius: 8,
    borderWidth: 2.5,
    paddingHorizontal: 2,
    paddingVertical: 3,
    alignItems: 'center',
    minWidth: 76,
    gap: 1,
  },
  arsenalChipVertical: {
    width: '100%',
    alignSelf: 'stretch',
    minWidth: 0,
    paddingHorizontal: 8,
    paddingVertical: 6,
  },
  arsenalChipDisabled: { opacity: 0.45 },
  chipHoldFill: {
    position: 'absolute',
    top: 0,
    left: 0,
    bottom: 0,
    backgroundColor: '#3B82F6',
  },
  chipHoldMessageRow: {
    minHeight: 8,
    alignItems: 'center',
    justifyContent: 'center',
  },
  chipHoldMessage: {
    fontSize: 9 * PITCH_BUTTON_FONT_SCALE,
    fontWeight: '900',
    color: '#93C5FD',
    letterSpacing: 0.4,
  },
  chipHoldMessageConfirming: {
    color: '#FFFFFF',
  },
  holdFill: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    borderRadius: 8,
    backgroundColor: 'rgba(0, 200, 83, 0.5)',
    pointerEvents: 'none',
  },
  recommendedPulseOverlay: {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    backgroundColor: '#10B981',
    borderRadius: 7,
  },
  chipNameVeloRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 6,
    flexWrap: 'nowrap',
    width: '100%',
    minWidth: 0,
  },
  chipStarsRow: {
    alignItems: 'center',
    justifyContent: 'center',
  },
  arsenalName: {
    fontSize: 15 * PITCH_BUTTON_FONT_SCALE,
    textAlign: 'center',
    fontFamily: PITCH_NAME_FONT,
    flexShrink: 1,
  },
  arsenalVelo: {
    fontSize: 10.5 * PITCH_BUTTON_FONT_SCALE,
    fontWeight: '600',
    fontVariant: ['tabular-nums'],
    flexShrink: 0,
  },
  gradeBanner: {
    paddingHorizontal: 6,
    paddingVertical: 2,
    borderRadius: 4,
    borderWidth: 1,
    alignItems: 'center',
    justifyContent: 'center',
    marginBottom: 3,
    alignSelf: 'center',
  },
  gradeBannerText: {
    fontSize: 8 * PITCH_BUTTON_FONT_SCALE,
    fontWeight: '800',
    letterSpacing: 0.6,
    textTransform: 'uppercase',
  },
  // ─── View transition & state manager styles ─────────────────────────────
  viewTransitionContainer: {
    width: '100%',
  },
  throwViewRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 10,
    width: '100%',
  },
  throwViewColumn: {
    width: '100%',
    gap: 6,
  },
  throwButtonHorizontalWrapper: {
    flex: 1,
  },
  pitchNameHeader: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingHorizontal: 12,
    paddingVertical: 10,
    borderRadius: 8,
    backgroundColor: 'rgba(255, 255, 255, 0.05)',
    borderWidth: 1,
    borderColor: 'rgba(255, 255, 255, 0.12)',
    minWidth: 170,
    gap: 12,
  },
  pitchNameHeaderVertical: {
    minWidth: 0,
    width: '100%',
    marginBottom: 4,
  },
  pitchNameText: {
    fontSize: 13,
    fontWeight: '800',
    color: '#FFF',
    letterSpacing: 0.5,
    flexShrink: 1,
    fontFamily: PITCH_NAME_FONT,
  },
  changePitchButton: {
    paddingHorizontal: 9,
    paddingVertical: 5,
    borderRadius: 6,
    backgroundColor: 'rgba(37, 99, 235, 0.2)',
    borderWidth: 1,
    borderColor: 'rgba(59, 130, 246, 0.5)',
    alignItems: 'center',
    justifyContent: 'center',
  },
  changePitchButtonDisabled: {
    opacity: 0.45,
  },
  changePitchButtonText: {
    fontSize: 9 * PITCH_BUTTON_FONT_SCALE,
    fontWeight: '800',
    color: '#93C5FD',
    letterSpacing: 0.5,
    textTransform: 'uppercase',
  },
  chipsViewRow: {
    flexDirection: 'row',
    alignItems: 'center',
    width: '100%',
  },
  chipsViewColumn: {
    width: '100%',
    gap: 6,
  },
});
