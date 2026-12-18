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
} from 'react-native';

/** Target charging sweet spot in milliseconds. */
const TARGET_SWEET_SPOT_MS = 1000.0;
/** Max charging hold duration before auto-release. */
const MAX_HOLD_MS = 1500.0;
/** Native driver isn't available on react-native-web. */
const USE_NATIVE_DRIVER = Platform.OS !== 'web';
import type {
  PitchArsenalItem,
  PitcherInfo,
  TimingTier,
} from '../../types/api';
import { Colors } from '../../theme/colors';
import { PITCH_NAME_FONT } from '../../theme/fonts';
import { evaluateChargingTiming } from '../../services/gamedayMath';
import {
  buildPitchInfoRows,
  formatShortPitchName,
  getPitchMedalStyle,
  type PitchInfoRow,
} from './pitchSelectorState';
import {
  computeBaselineEffectiveness,
  calculateCombinedEffectiveCommand,
} from '../../services/effectivenessModel';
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
  /** Callback reporting charging progress (0.0 to 1.5) or null when not charging. */
  onChargingProgress?: (progress: number | null) => void;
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
  staminaPct: number;
  confidencePct: number;
  layout?: 'horizontal' | 'vertical';
}

function PitcherMetersSection({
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
    <View style={isVertical ? styles.metersColumn : styles.metersRow}>
      {/* Stamina Meter */}
      <View
        style={styles.meterContainer}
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
        style={styles.meterContainer}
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
  onChargingProgress,
  staminaPct = 100,
  confidencePct = 50,
  pitchConfidences,
  effectivenessPct,
  pitchEffectiveness,
  onViewModeChange,
}: PitchSelectorWidgetProps) {
  const isVertical = layout === 'vertical';

  const pitchNames = useMemo(
    () => (pitcher.arsenal ?? []).map((p) => p.name),
    [pitcher.arsenal],
  );
  const [viewMode, setViewMode] = useState<WidgetViewMode>(() =>
    resolveInitialWidgetViewMode(selectedPitchName, pitchNames)
  );
  const [showPitchInfo, setShowPitchInfo] = useState(false);

  useEffect(() => {
    onViewModeChange?.(viewMode);
  }, [viewMode, onViewModeChange]);

  const isMountedRef = useRef(true);
  const isTransitioningRef = useRef(false);
  const fadeAnim = useRef(new Animated.Value(1)).current;
  const prevActionPendingRef = useRef(isActionPending);

  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
      fadeAnim.stopAnimation();
      if (rafIdRef.current != null) {
        cancelAnimationFrame(rafIdRef.current);
      }
      isChargingRef.current = false;
    };
  }, [fadeAnim]);

  useEffect(() => {
    if (shouldResetToChipsOnPitchComplete(prevActionPendingRef.current, isActionPending)) {
      setViewMode('chips');
      fadeAnim.setValue(1);
      isTransitioningRef.current = false;
    }
    prevActionPendingRef.current = isActionPending;
  }, [isActionPending, fadeAnim]);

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

  const handleSelectPitch = useCallback(
    (name: string) => {
      if (!canSwitchOrSelectPitch(disabled, isActionPending)) return;
      onSelectPitchName(name);
      switchView('throw');
    },
    [disabled, isActionPending, onSelectPitchName, switchView],
  );

  const pressStartTimeRef = useRef<number | null>(null);
  const rafIdRef = useRef<number | null>(null);
  const isChargingRef = useRef(false);
  const [isCharging, setIsCharging] = useState(false);
  const [chargeRatio, setChargeRatio] = useState(0);

  const handlePressIn = useCallback(() => {
    if (disabled || isActionPending || !selectedPitchName) return;
    pressStartTimeRef.current = performance.now();
    isChargingRef.current = true;
    setIsCharging(true);
    setChargeRatio(0);
    onChargingProgress?.(0);

    const loop = () => {
      if (!isChargingRef.current || pressStartTimeRef.current == null) return;
      const now = performance.now();
      const elapsed = now - pressStartTimeRef.current;
      const ratio = elapsed / TARGET_SWEET_SPOT_MS;
      setChargeRatio(ratio);
      onChargingProgress?.(Math.min(ratio, 1.5));

      if (elapsed >= MAX_HOLD_MS) {
        // Auto-release at 1500ms max hold (LATE • POOR)
        if (rafIdRef.current != null) {
          cancelAnimationFrame(rafIdRef.current);
          rafIdRef.current = null;
        }
        isChargingRef.current = false;
        setIsCharging(false);
        setChargeRatio(0);
        pressStartTimeRef.current = null;
        onChargingProgress?.(null);
        onThrowPitch('POOR', 'LATE • POOR');
        return;
      }
      rafIdRef.current = requestAnimationFrame(loop);
    };
    rafIdRef.current = requestAnimationFrame(loop);
  }, [disabled, isActionPending, selectedPitchName, onChargingProgress, onThrowPitch]);

  const handlePressOut = useCallback(() => {
    if (!isChargingRef.current || pressStartTimeRef.current == null) return;
    if (rafIdRef.current != null) {
      cancelAnimationFrame(rafIdRef.current);
      rafIdRef.current = null;
    }
    const now = performance.now();
    const elapsed = now - pressStartTimeRef.current;
    isChargingRef.current = false;
    setIsCharging(false);
    setChargeRatio(0);
    pressStartTimeRef.current = null;
    onChargingProgress?.(null);

    const selectedPitchItem = (pitcher.arsenal ?? []).find((p) => p.name === selectedPitchName);
    const selectedPitchEff =
      (selectedPitchName && pitchEffectiveness?.[selectedPitchName] != null)
        ? pitchEffectiveness[selectedPitchName]
        : (selectedPitchItem
          ? computeBaselineEffectiveness(
            selectedPitchItem.velocity_mph ?? 93,
            selectedPitchItem.break_rating ?? 75,
            selectedPitchItem.spin_rpm ?? 2400,
            selectedPitchItem.control_rating ?? 75,
          )
          : 80.0);

    const result = evaluateChargingTiming(elapsed, TARGET_SWEET_SPOT_MS, selectedPitchEff);
    onThrowPitch(result.timingTier, result.timingLabel);
  }, [pitcher.arsenal, selectedPitchName, pitchEffectiveness, onChargingProgress, onThrowPitch]);

  const pitcherControl = pitcher.control ?? 75;
  const pitchInfoRows = useMemo(
    () =>
      buildPitchInfoRows(pitcher.arsenal, {
        pitchEffectiveness,
        confidencePct,
        pitcherControl,
      }),
    [pitcher.arsenal, pitchEffectiveness, confidencePct, pitcherControl],
  );

  const chips = useMemo(() => {
    return (pitcher.arsenal ?? []).map((item) => {
      const itemEff =
        pitchEffectiveness?.[item.name] ??
        computeBaselineEffectiveness(
          item.velocity_mph ?? 93,
          item.break_rating ?? 75,
          item.spin_rpm ?? 2400,
          item.control_rating ?? 75,
        );
      return (
        <ArsenalChip
          key={item.name}
          item={item}
          layout={layout}
          isSelected={item.name === selectedPitchName}
          isRecommended={item.name === recommendedPitch}
          disabled={isActionPending || disabled}
          onSelect={() => handleSelectPitch(item.name)}
          effectiveness={itemEff}
          confidencePct={confidencePct}
          pitcherControl={pitcherControl}
        />
      );
    });
  }, [
    pitcher.arsenal,
    pitchEffectiveness,
    layout,
    selectedPitchName,
    recommendedPitch,
    isActionPending,
    disabled,
    handleSelectPitch,
    confidencePct,
    pitcherControl,
  ]);

  const buttonDisabled = disabled || isActionPending || !selectedPitchName;

  const renderPitchNameHeader = (vertical: boolean) => (
    <View style={[styles.pitchNameHeader, vertical && styles.pitchNameHeaderVertical]}>
      <Text
        style={styles.pitchNameText}
        numberOfLines={1}
        accessibilityRole="header"
        accessibilityLabel={`Selected pitch: ${selectedPitchName || 'None'}`}
      >
        {selectedPitchName ? formatShortPitchName(selectedPitchName) : 'PITCH'}
      </Text>
      <TouchableOpacity
        onPress={() => switchView('chips')}
        disabled={disabled || isActionPending}
        style={[
          styles.changePitchButton,
          (disabled || isActionPending) && styles.changePitchButtonDisabled,
        ]}
        activeOpacity={0.75}
        accessibilityRole="button"
        accessibilityLabel="Change selected pitch"
        accessibilityState={{ disabled: disabled || isActionPending }}
      >
        <Text style={styles.changePitchButtonText}>Change Pitch</Text>
      </TouchableOpacity>
    </View>
  );

  // During pitch execution (isActionPending is true), hide the widget completely.
  if (isActionPending) {
    return null;
  }

  return (
    <View style={[styles.container, isVertical && styles.containerVertical]}>

      {/* Info toggle pinned to the top-right of the pitch menu */}
      <View style={styles.pitchInfoHeaderRow}>
        <TouchableOpacity
          onPress={() => setShowPitchInfo((shown) => !shown)}
          activeOpacity={0.75}
          style={[
            styles.pitchInfoButton,
            showPitchInfo && styles.pitchInfoButtonActive,
          ]}
          accessibilityRole="button"
          accessibilityLabel={showPitchInfo ? 'Hide pitch info' : 'Show pitch info'}
          accessibilityState={{ expanded: showPitchInfo }}
        >
          <Text style={styles.pitchInfoButtonText}>{showPitchInfo ? '×' : 'i'}</Text>
        </TouchableOpacity>
      </View>

      {/* Stamina & Confidence Status Bars Above the Pitches */}
      <PitcherMetersSection
        staminaPct={staminaPct}
        confidencePct={confidencePct}
        layout={layout}
      />

      {/* Pitches and pitch info are mutually exclusive views */}
      {showPitchInfo ? (
        <PitchInfoPanel rows={pitchInfoRows} />
      ) : (
        <>
          {/* Animated view switch container */}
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
            {viewMode === 'throw' ? (
              isVertical ? (
                <View style={styles.throwViewColumn}>
                  {renderPitchNameHeader(true)}
                  <ThrowButton
                    disabled={buttonDisabled}
                    isCharging={isCharging}
                    chargeRatio={chargeRatio}
                    onPressIn={handlePressIn}
                    onPressOut={handlePressOut}
                    layout="vertical"
                  />
                </View>
              ) : (
                <View style={styles.throwViewRow}>
                  {renderPitchNameHeader(false)}
                  <View style={styles.throwButtonHorizontalWrapper}>
                    <ThrowButton
                      disabled={buttonDisabled}
                      isCharging={isCharging}
                      chargeRatio={chargeRatio}
                      onPressIn={handlePressIn}
                      onPressOut={handlePressOut}
                      layout="horizontal"
                    />
                  </View>
                </View>
              )
            ) : (
              isVertical ? (
                <View style={styles.chipsViewColumn}>
                  <View style={styles.arsenalColumn}>
                    {chips}
                  </View>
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
              )
            )}
          </Animated.View>
        </>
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
      prev.onViewModeChange === next.onViewModeChange &&
      prev.onChargingProgress === next.onChargingProgress &&
      prev.onSelectPitchName === next.onSelectPitchName &&
      prev.onThrowPitch === next.onThrowPitch
    );
  },
);

function PitchInfoPanel({ rows }: { rows: PitchInfoRow[] }) {
  if (rows.length === 0) return null;
  return (
    <View style={styles.pitchInfoPanel} accessibilityLabel="Pitch info">
      <Text style={styles.pitchInfoTitle}>PITCH INFO</Text>
      {rows.map((row) => (
        <View key={row.name} style={styles.pitchInfoRow}>
          <View style={styles.pitchInfoRowHeader}>
            <Text style={styles.pitchInfoName} numberOfLines={1}>
              {row.shortName}
            </Text>
            <Text
              style={[
                styles.pitchInfoTier,
                { color: row.tierColor, borderColor: row.borderColor },
              ]}
            >
              {row.tier}
            </Text>
          </View>
          <Text style={styles.pitchInfoMeta} numberOfLines={2}>
            LVL {row.level} · VEL {row.velocityDisplay}
          </Text>
          <Text style={styles.pitchInfoMeta} numberOfLines={2}>
            BRK {row.breakDisplay}
          </Text>
        </View>
      ))}
    </View>
  );
}

// ─── Dedicated THROW Button ──────────────────────────────────────────────────

interface ThrowButtonProps {
  disabled?: boolean;
  isCharging: boolean;
  chargeRatio: number;
  onPressIn: () => void;
  onPressOut: () => void;
  layout?: 'horizontal' | 'vertical';
}

function ThrowButton({
  disabled = false,
  isCharging,
  chargeRatio,
  onPressIn,
  onPressOut,
  layout = 'horizontal',
}: ThrowButtonProps) {
  const isVertical = layout === 'vertical';

  let dynamicColor = '#2563EB'; // Base Blue
  let timingHint = 'HOLD TO THROW';
  if (isCharging) {
    if (chargeRatio < 0.65) {
      dynamicColor = '#EF4444'; // Red
      timingHint = 'EARLY • POOR';
    } else if (chargeRatio < 0.85) {
      dynamicColor = '#F59E0B'; // Amber
      timingHint = 'EARLY • OKAY';
    } else if (chargeRatio < 0.95) {
      dynamicColor = '#10B981'; // Green
      timingHint = 'EARLY • GOOD';
    } else if (chargeRatio <= 1.05) {
      dynamicColor = '#00E5FF'; // Cyan sweet spot!
      timingHint = 'PERFECT!';
    } else if (chargeRatio <= 1.15) {
      dynamicColor = '#10B981'; // Green
      timingHint = 'LATE • GOOD';
    } else if (chargeRatio <= 1.35) {
      dynamicColor = '#F59E0B'; // Amber
      timingHint = 'LATE • OKAY';
    } else {
      dynamicColor = '#EF4444'; // Red
      timingHint = 'LATE • POOR';
    }
  }

  const fillPercent = Math.min(100, Math.max(0, (chargeRatio / 1.0) * 100));

  return (
    <TouchableOpacity
      activeOpacity={0.9}
      onPressIn={onPressIn}
      onPressOut={onPressOut}
      disabled={disabled}
      accessibilityRole="button"
      accessibilityLabel={
        isCharging
          ? (chargeRatio >= 0.95 && chargeRatio <= 1.05 ? 'Release now' : 'Charging pitch')
          : 'Throw pitch'
      }
      accessibilityHint="Press and hold to charge, release in the sweet spot"
      accessibilityState={{ disabled, busy: isCharging }}
      style={[
        styles.throwButton,
        isVertical ? styles.throwButtonVertical : styles.throwButtonHorizontal,
        disabled && styles.throwButtonDisabled,
        isCharging && { borderColor: dynamicColor },
      ]}
    >
      {/* Background Charging Fill */}
      {isCharging && (
        <View
          style={[
            styles.throwButtonFill,
            {
              width: `${fillPercent}%`,
              backgroundColor: dynamicColor,
              opacity: 0.35,
            },
          ]}
        />
      )}

      <View style={styles.throwButtonContent}>
        <Text
          style={[
            styles.throwButtonText,
            isCharging && { color: dynamicColor },
            disabled && { color: Colors.textMuted },
          ]}
        >
          {isCharging ? (chargeRatio >= 0.95 && chargeRatio <= 1.05 ? 'RELEASE NOW!' : 'CHARGING...') : 'THROW'}
        </Text>
        <Text
          style={[
            styles.throwButtonSubtext,
            isCharging && { color: dynamicColor },
          ]}
        >
          {isCharging
            ? `${(chargeRatio * 1000).toFixed(0)} ms • ${timingHint}`
            : disabled
              ? 'READY'
              : 'PRESS & HOLD'}
        </Text>
      </View>
    </TouchableOpacity>
  );
}

// ─── Arsenal Chip ────────────────────────────────────────────────────────────

const ArsenalChip = React.memo(function ArsenalChip({
  item,
  layout = 'horizontal',
  isSelected,
  isRecommended,
  disabled = false,
  onSelect,
  effectiveness = 80,
  confidencePct = 50,
  pitcherControl = 75,
}: {
  item: PitchArsenalItem;
  layout?: 'horizontal' | 'vertical';
  isSelected: boolean;
  isRecommended?: boolean;
  disabled?: boolean;
  onSelect: () => void;
  effectiveness?: number;
  confidencePct?: number;
  pitcherControl?: number;
}) {
  const chipEffectiveness = Math.max(0, Math.min(100, effectiveness));
  const baseCmd = item.command ?? item.control_rating ?? pitcherControl;
  const effCmd = calculateCombinedEffectiveCommand(
    baseCmd,
    confidencePct,
    chipEffectiveness,
    item.id || item.name,
  );
  const medalStyle = getPitchMedalStyle(effCmd);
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

  return (
    <TouchableOpacity
      onPress={onSelect}
      disabled={disabled}
      activeOpacity={0.85}
      accessibilityRole="button"
      accessibilityLabel={`${item.name}, ${formatVelocityRange(item)}, effectiveness ${Math.round(chipEffectiveness)} percent${isRecommended ? ', recommended' : ''}`}
      accessibilityState={{ selected: isSelected, disabled }}
      style={[
        styles.arsenalChip,
        layout === 'vertical' && styles.arsenalChipVertical,
        disabled && styles.arsenalChipDisabled,
        {
          backgroundColor: isSelected ? 'rgba(37, 99, 235, 0.22)' : 'transparent',
          borderColor: medalStyle.border,
          borderWidth: isSelected ? 2 : 1.5,
        },
      ]}
    >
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
        {isSelected && <View style={styles.arsenalDot} />}
        <Text
          style={[
            styles.arsenalName,
            {
              fontWeight: isSelected ? '700' : '600',
              color: isSelected ? '#FFF' : Colors.textPrimary,
            },
          ]}
          numberOfLines={1}
        >
          {formatShortPitchName(item.name)}
        </Text>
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
    borderWidth: 1,
    borderColor: Colors.borderPrimary,
  },
  containerVertical: {
    padding: 10,
    gap: 8,
    backgroundColor: 'rgba(10, 18, 28, 0.92)',
  },
  pitchInfoHeaderRow: {
    flexDirection: 'row',
    justifyContent: 'flex-end',
    alignItems: 'center',
    marginBottom: -4,
  },
  pitchInfoButton: {
    width: 22,
    height: 22,
    borderRadius: 11,
    borderWidth: 1,
    borderColor: 'rgba(255, 255, 255, 0.28)',
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: 'rgba(255, 255, 255, 0.05)',
  },
  pitchInfoButtonActive: {
    borderColor: '#67E8F9',
    backgroundColor: 'rgba(103, 232, 249, 0.16)',
  },
  pitchInfoButtonText: {
    fontSize: 12,
    fontWeight: '900',
    color: Colors.textPrimary,
    lineHeight: 14,
  },
  pitchInfoPanel: {
    borderWidth: 1,
    borderColor: 'rgba(255, 255, 255, 0.14)',
    borderRadius: 8,
    backgroundColor: 'rgba(10, 18, 28, 0.88)',
    paddingHorizontal: 8,
    paddingVertical: 6,
    gap: 6,
  },
  pitchInfoTitle: {
    fontSize: 8,
    fontWeight: '800',
    letterSpacing: 0.8,
    color: Colors.textSecondary,
  },
  pitchInfoRow: {
    gap: 1,
  },
  pitchInfoRowHeader: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: 6,
  },
  pitchInfoName: {
    flex: 1,
    fontSize: 10,
    fontWeight: '800',
    color: Colors.textPrimary,
  },
  pitchInfoTier: {
    fontSize: 7.5,
    fontWeight: '900',
    letterSpacing: 0.4,
    borderWidth: 1,
    borderRadius: 3,
    paddingHorizontal: 4,
    paddingVertical: 0.5,
    backgroundColor: 'transparent',
  },
  pitchInfoMeta: {
    fontSize: 8.5,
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
  metersRow: {
    flexDirection: 'row',
    gap: 12,
    paddingVertical: 2,
    marginBottom: 4,
  },
  metersColumn: {
    gap: 6,
    paddingVertical: 2,
    marginBottom: 4,
  },
  meterContainer: {
    flex: 1,
    gap: 3,
  },
  meterLabelRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
  },
  meterTitle: {
    fontSize: 9,
    fontWeight: '700',
    color: Colors.textSecondary,
    letterSpacing: 0.6,
    textTransform: 'uppercase',
    flex: 1,
    marginRight: 6,
  },
  meterValue: {
    fontSize: 10,
    fontWeight: '800',
    fontVariant: ['tabular-nums'],
  },
  meterTrack: {
    height: 5,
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
    gap: 8,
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
    fontSize: 13,
    fontWeight: '900',
    color: '#FFF',
    letterSpacing: 1.0,
  },
  throwButtonSubtext: {
    fontSize: 9,
    fontWeight: '700',
    color: Colors.textMuted,
    letterSpacing: 0.4,
    marginTop: 2,
  },
  arsenalColumn: {
    gap: 6,
  },
  arsenalChip: {
    flex: 1,
    position: 'relative',
    overflow: 'hidden',
    borderRadius: 8,
    borderWidth: 1,
    paddingHorizontal: 10,
    paddingVertical: 8,
    alignItems: 'center',
    minWidth: 132,
    gap: 3,
  },
  arsenalChipVertical: {
    width: '100%',
    minWidth: 0,
    paddingHorizontal: 10,
    paddingVertical: 6,
  },
  arsenalChipDisabled: { opacity: 0.45 },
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
  arsenalDot: {
    width: 6,
    height: 6,
    borderRadius: 3,
    backgroundColor: Colors.yellow,
    flexShrink: 0,
  },
  arsenalName: {
    fontSize: 12,
    textAlign: 'center',
    fontFamily: PITCH_NAME_FONT,
    flexShrink: 1,
  },
  arsenalVelo: {
    fontSize: 10.5,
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
    fontSize: 8,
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
    fontSize: 9,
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
