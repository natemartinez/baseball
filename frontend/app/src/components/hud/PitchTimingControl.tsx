import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  Image,
  StyleSheet,
  Text,
  TouchableOpacity,
  View,
} from 'react-native';
import Svg, { Ellipse, Line, Path } from 'react-native-svg';

import type { TimingTier } from '../../types/api';
import {
  PITCH_TIMING_MAX_HOLD_MS,
  PITCH_TIMING_OUTCOME_HOLD_MS,
  PITCH_TIMING_TARGET_MS,
  buildPitchTimingArc,
  resolvePitchTimingOutcome,
  type PitchTimingOutcome,
} from './pitchTimingUi';

const PRESS_ICON_IMAGE = require('../../../assets/press_icon.png');

export interface PitchTimingControlProps {
  selectedPitchName: string;
  disabled?: boolean;
  isActionPending?: boolean;
  pitchEffectiveness?: number;
  layout?: 'horizontal' | 'vertical';
  onChangePitch: () => void;
  onThrowPitch: (timingTier: TimingTier, timingLabel: string) => void;
}

export function PitchTimingControl({
  selectedPitchName,
  disabled = false,
  isActionPending = false,
  pitchEffectiveness = 80,
  layout = 'horizontal',
  onChangePitch,
  onThrowPitch,
}: PitchTimingControlProps) {
  const isVertical = layout === 'vertical';
  const ringSize = isVertical ? 180 : 160;
  const ringCenter = ringSize / 2;
  const ringRadius = ringCenter - 14;
  const iconSize = Math.round(ringSize * 0.5);

  const isMountedRef = useRef(true);
  const rafIdRef = useRef<number | null>(null);
  const pressStartTimeRef = useRef<number | null>(null);
  const isChargingRef = useRef(false);
  const committedRef = useRef(false);
  const thrownRef = useRef(false);
  const outcomeTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const [isCharging, setIsCharging] = useState(false);
  const [chargeRatio, setChargeRatio] = useState(0);
  const [outcome, setOutcome] = useState<PitchTimingOutcome | null>(null);

  const cancelRaf = useCallback(() => {
    if (rafIdRef.current != null) {
      cancelAnimationFrame(rafIdRef.current);
      rafIdRef.current = null;
    }
  }, []);

  const cancelOutcomeTimer = useCallback(() => {
    if (outcomeTimerRef.current != null) {
      clearTimeout(outcomeTimerRef.current);
      outcomeTimerRef.current = null;
    }
  }, []);

  const resetTiming = useCallback(() => {
    cancelRaf();
    cancelOutcomeTimer();
    isChargingRef.current = false;
    pressStartTimeRef.current = null;
    committedRef.current = false;
    thrownRef.current = false;
    if (isMountedRef.current) {
      setIsCharging(false);
      setChargeRatio(0);
      setOutcome(null);
    }
  }, [cancelRaf, cancelOutcomeTimer]);

  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
      cancelRaf();
      cancelOutcomeTimer();
      isChargingRef.current = false;
      pressStartTimeRef.current = null;
      committedRef.current = false;
      thrownRef.current = false;
    };
  }, [cancelRaf, cancelOutcomeTimer]);

  useEffect(() => {
    if (disabled || isActionPending) {
      resetTiming();
    }
  }, [disabled, isActionPending, resetTiming]);

  useEffect(() => {
    resetTiming();
  }, [selectedPitchName, resetTiming]);

  const presentOutcome = useCallback(
    (outcome: PitchTimingOutcome, releaseRatio: number) => {
      if (committedRef.current || !isMountedRef.current) return;
      committedRef.current = true;
      cancelRaf();
      isChargingRef.current = false;
      pressStartTimeRef.current = null;
      setIsCharging(false);
      setChargeRatio(
        Number.isFinite(releaseRatio) ? Math.max(0, releaseRatio) : 0,
      );
      setOutcome(outcome);
      outcomeTimerRef.current = setTimeout(() => {
        outcomeTimerRef.current = null;
        if (!isMountedRef.current || thrownRef.current) return;
        thrownRef.current = true;
        onThrowPitch(outcome.timingTier, outcome.timingLabel);
      }, PITCH_TIMING_OUTCOME_HOLD_MS);
    },
    [cancelRaf, onThrowPitch],
  );

  const handlePressIn = useCallback(() => {
    if (
      disabled ||
      isActionPending ||
      !selectedPitchName ||
      committedRef.current ||
      outcome != null ||
      isChargingRef.current
    ) {
      return;
    }
    pressStartTimeRef.current = performance.now();
    isChargingRef.current = true;
    setIsCharging(true);
    setChargeRatio(0);

    const loop = () => {
      if (!isChargingRef.current || pressStartTimeRef.current == null) return;
      const elapsed = performance.now() - pressStartTimeRef.current;
      if (elapsed >= PITCH_TIMING_MAX_HOLD_MS) {
        presentOutcome(
          resolvePitchTimingOutcome(PITCH_TIMING_MAX_HOLD_MS, pitchEffectiveness),
          elapsed / PITCH_TIMING_TARGET_MS,
        );
        return;
      }
      setChargeRatio(elapsed / PITCH_TIMING_TARGET_MS);
      rafIdRef.current = requestAnimationFrame(loop);
    };
    rafIdRef.current = requestAnimationFrame(loop);
  }, [
    disabled,
    isActionPending,
    selectedPitchName,
    outcome,
    pitchEffectiveness,
    presentOutcome,
  ]);

  const handlePressOut = useCallback(() => {
    if (!isChargingRef.current || pressStartTimeRef.current == null) return;
    const elapsed = performance.now() - pressStartTimeRef.current;
    isChargingRef.current = false;
    pressStartTimeRef.current = null;
    presentOutcome(
      resolvePitchTimingOutcome(elapsed, pitchEffectiveness),
      elapsed / PITCH_TIMING_TARGET_MS,
    );
  }, [pitchEffectiveness, presentOutcome]);

  const handleChangePitch = useCallback(() => {
    if (disabled || isActionPending || isChargingRef.current || outcome != null) {
      return;
    }
    resetTiming();
    onChangePitch();
  }, [disabled, isActionPending, outcome, resetTiming, onChangePitch]);

  const outcomeActive = outcome != null;
  const buttonDisabled = disabled || isActionPending || !selectedPitchName;
  const circleDisabled = buttonDisabled || outcomeActive;
  const changeDisabled = buttonDisabled || isCharging || outcomeActive;
  const liveOutcome = isCharging
    ? resolvePitchTimingOutcome(chargeRatio * 1000, pitchEffectiveness)
    : null;
  const activeOutcome = outcome ?? liveOutcome;
  const accentColor = activeOutcome?.color ?? '#3B82F6';
  const showArc = (isCharging || outcomeActive) && Boolean(activeOutcome);
  const arc = buildPitchTimingArc(
    ringCenter,
    ringCenter,
    ringRadius,
    ringRadius,
    chargeRatio,
  );

  const ringControl = (
    <TouchableOpacity
      activeOpacity={0.9}
      onPressIn={handlePressIn}
      onPressOut={handlePressOut}
      disabled={circleDisabled}
      hitSlop={8}
      accessibilityRole="button"
      accessibilityLabel={
        outcomeActive && outcome
          ? `Timing outcome ${outcome.timingLabel}`
          : isCharging
            ? 'Charging pitch'
            : 'Hold inside the pitch timing circle to throw'
      }
      accessibilityHint="Press and hold inside the timing circle, release in the sweet spot"
      accessibilityState={{ disabled: circleDisabled, busy: isCharging }}
      style={[
        styles.ringStage,
        { width: ringSize, height: ringSize },
        buttonDisabled && styles.ringStageDisabled,
        isCharging && styles.ringStageCharging,
      ]}
    >
      <Svg
        width={ringSize}
        height={ringSize}
        style={StyleSheet.absoluteFill}
        pointerEvents="none"
      >
        <Ellipse
          cx={ringCenter}
          cy={ringCenter}
          rx={ringRadius}
          ry={ringRadius}
          stroke="rgba(75, 85, 99, 0.5)"
          strokeWidth={3}
          fill="rgba(13, 19, 26, 0.55)"
        />
        {showArc && arc.arcD ? (
          <Path
            d={arc.arcD}
            stroke={accentColor}
            strokeWidth={4}
            fill="none"
            strokeLinecap="round"
          />
        ) : null}
        <Line
          x1={ringCenter}
          y1={ringCenter - ringRadius - 5}
          x2={ringCenter}
          y2={ringCenter - ringRadius + 5}
          stroke="#FFFFFF"
          strokeWidth={2.5}
        />
      </Svg>
      <View style={styles.pressIconCenter} pointerEvents="none">
        <Image
          source={PRESS_ICON_IMAGE}
          style={{ width: iconSize, height: iconSize }}
          resizeMode="contain"
        />
      </View>
    </TouchableOpacity>
  );

  const status = activeOutcome ? (
    <View style={styles.statusBlock} pointerEvents="none">
      <Text
        accessibilityLiveRegion="polite"
        style={[styles.statusOutcome, { color: activeOutcome.color }]}
        numberOfLines={1}
      >
        {activeOutcome.timingLabel}
      </Text>
    </View>
  ) : null;

  const cancelButton = (
    <TouchableOpacity
      onPress={handleChangePitch}
      disabled={changeDisabled}
      activeOpacity={0.7}
      hitSlop={8}
      style={[
        styles.cancelPitchButton,
        changeDisabled && styles.cancelPitchButtonDisabled,
      ]}
      accessibilityRole="button"
      accessibilityLabel="Cancel pitch and return to pitch selection"
      accessibilityState={{ disabled: changeDisabled }}
    >
      <Text style={styles.cancelPitchButtonText}>✕ Cancel Pitch</Text>
    </TouchableOpacity>
  );

  if (isVertical) {
    return (
      <View style={styles.containerVertical}>
        {ringControl}
        {status}
        {cancelButton}
      </View>
    );
  }

  return (
    <View style={styles.containerHorizontal}>
      <View style={styles.timingColumn}>
        {ringControl}
        {cancelButton}
      </View>
      {status ? <View style={styles.horizontalRight}>{status}</View> : null}
    </View>
  );
}

const styles = StyleSheet.create({
  containerVertical: {
    width: '100%',
    alignItems: 'center',
    gap: 8,
  },
  containerHorizontal: {
    width: '100%',
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 12,
  },
  timingColumn: {
    alignItems: 'center',
    justifyContent: 'center',
    gap: 6,
    flexShrink: 0,
  },
  horizontalRight: {
    flex: 1,
    minWidth: 0,
    alignItems: 'center',
    justifyContent: 'center',
  },
  ringStage: {
    position: 'relative',
    alignItems: 'center',
    justifyContent: 'center',
    flexShrink: 0,
    borderRadius: 999,
  },
  ringStageDisabled: {
    opacity: 0.45,
  },
  ringStageCharging: {
    transform: [{ scale: 0.97 }],
  },
  pressIconCenter: {
    position: 'absolute',
    top: 0,
    right: 0,
    bottom: 0,
    left: 0,
    alignItems: 'center',
    justifyContent: 'center',
  },
  cancelPitchButton: {
    marginTop: 2,
    paddingHorizontal: 10,
    paddingVertical: 5,
    borderRadius: 6,
    backgroundColor: 'rgba(239, 68, 68, 0.12)',
    borderWidth: 1,
    borderColor: 'rgba(239, 68, 68, 0.4)',
    alignItems: 'center',
    justifyContent: 'center',
  },
  cancelPitchButtonDisabled: {
    opacity: 0.4,
  },
  cancelPitchButtonText: {
    fontSize: 10,
    fontWeight: '800',
    color: '#FCA5A5',
    letterSpacing: 0.4,
  },
  statusBlock: {
    alignItems: 'center',
    justifyContent: 'center',
  },
  statusOutcome: {
    fontSize: 14,
    fontWeight: '900',
    letterSpacing: 0.8,
  },
});
