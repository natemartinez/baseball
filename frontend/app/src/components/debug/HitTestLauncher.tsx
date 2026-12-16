import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TouchableOpacity,
  View,
  type GestureResponderEvent,
} from 'react-native';
import Svg, { Circle, Line, Path, Rect, Text as SvgText } from 'react-native-svg';

import {
  FIELD_PICKER_TRAJECTORY_PRESETS,
  HIT_PRESETS,
  buildActiveBattedBallFromBackendTrace,
  buildActiveBattedBallFromPreset,
  calculateRemainingLifecycleMs,
  statcastToSvgPoint,
  svgPointToStatcast,
  type BackendDebugBattedBall,
  type HitPreset,
} from './hitPresets';
import { FIELDERS, FIELDING_ZONES } from '../../services/fielders';
import { resolveApiBaseUrl } from '../../services/HttpGameService';
import { getClientSessionId } from '../../services/sessionId';
import type { ActiveBattedBallData, GameCameraMode } from '../gamefield/types';
import { useGameStore } from '../../store/gameStore';
import { Colors } from '../../theme/colors';

const MINI_FIELD_SIZE = 220;

interface DebugTelemetrySummary {
  call: string;
  fieldingType: string | null;
  fielderId: string | null;
  evMph: number;
  laDeg: number;
  distanceFt: number;
  pitchLabel?: string;
}

export interface HitTestLauncherProps {
  onLaunchBattedBall: (battedBall: ActiveBattedBallData) => void;
  onSetCameraMode?: (mode: GameCameraMode | null) => void;
  onSetCameraHold?: (hold: boolean) => void;
  onReset: () => void;
}

const CONTACT_DELAY_MS = 160;
const LANDING_HOLD_MS = 1200;

function categoryBadge(category: HitPreset['category']) {
  switch (category) {
    case 'grounder':
      return { label: '⚡ GROUNDER', color: '#f59e0b', bg: 'rgba(245, 158, 11, 0.18)' };
    case 'line_drive':
      return { label: '🚀 LINE DRIVE', color: '#38bdf8', bg: 'rgba(56, 189, 248, 0.18)' };
    case 'fly_ball':
      return { label: '🦅 FLY BALL', color: '#a855f7', bg: 'rgba(168, 85, 247, 0.18)' };
    case 'home_run':
      return { label: '💥 HOME RUN', color: '#ef4444', bg: 'rgba(239, 68, 68, 0.18)' };
    default:
      return { label: 'HIT', color: '#94a3b8', bg: 'rgba(148, 163, 184, 0.18)' };
  }
}

/**
 * Floating, plug-and-play debug launcher to activate different hit trajectories
 * and test camera tracking, physics, and catch framing.
 */
export const HitTestLauncher = React.memo(function HitTestLauncher({
  onLaunchBattedBall,
  onSetCameraMode,
  onSetCameraHold,
  onReset,
}: HitTestLauncherProps) {
  const [isOpen, setIsOpen] = useState(false);
  const [activePresetId, setActivePresetId] = useState<string | null>(null);
  const [launchAngle, setLaunchAngle] = useState<number>(30);
  const [evOverride, setEvOverride] = useState<number | null>(null);
  const [selectedTarget, setSelectedTarget] = useState<{ xFt: number; yFt: number } | null>(null);
  const [lastIntercept, setLastIntercept] = useState<{ xFt: number; yFt: number; fielded: boolean } | null>(null);
  const [telemetry, setTelemetry] = useState<DebugTelemetrySummary | null>(null);

  const isPaused = useGameStore((s) => s.isBattedBallPaused);
  const toggleBattedBallPaused = useGameStore((s) => s.toggleBattedBallPaused);
  const setBattedBallPaused = useGameStore((s) => s.setBattedBallPaused);
  const showDebugZones = useGameStore((s) => s.showDebugZones);
  const toggleDebugZones = useGameStore((s) => s.toggleDebugZones);

  const seqRef = useRef(0);
  const timer1Ref = useRef<ReturnType<typeof setTimeout> | null>(null);
  const timer2Ref = useRef<ReturnType<typeof setTimeout> | null>(null);
  const launchStartTimeRef = useRef(0);
  const remainingMsRef = useRef(0);

  const clearAllTimers = useCallback(() => {
    if (timer1Ref.current) {
      clearTimeout(timer1Ref.current);
      timer1Ref.current = null;
    }
    if (timer2Ref.current) {
      clearTimeout(timer2Ref.current);
      timer2Ref.current = null;
    }
  }, []);

  useEffect(() => {
    return () => {
      clearAllTimers();
      setBattedBallPaused(false);
      onSetCameraMode?.(null);
      onSetCameraHold?.(false);
      onReset();
    };
  }, [clearAllTimers, setBattedBallPaused, onSetCameraMode, onSetCameraHold, onReset]);

  const scheduleBattedBallLifecycle = useCallback(
    (battedBall: ActiveBattedBallData, startedAt: number) => {
      const elapsedFetchMs = Date.now() - startedAt;
      const remainingDelayMs = Math.max(0, CONTACT_DELAY_MS - elapsedFetchMs);

      timer1Ref.current = setTimeout(() => {
        onLaunchBattedBall(battedBall);
        onSetCameraMode?.(battedBall.isGrounder ? 'GROUNDER' : 'TRACKING');
        onSetCameraHold?.(true);
      }, remainingDelayMs);

      const flightDurationMs = battedBall.hangTime * 1000;
      const totalLifecycleMs = remainingDelayMs + flightDurationMs + LANDING_HOLD_MS;
      launchStartTimeRef.current = Date.now();
      remainingMsRef.current = totalLifecycleMs;

      timer2Ref.current = setTimeout(() => {
        setActivePresetId(null);
        setBattedBallPaused(false);
        onSetCameraMode?.(null);
        onSetCameraHold?.(false);
        onReset();
      }, totalLifecycleMs);
    },
    [onLaunchBattedBall, onSetCameraMode, onSetCameraHold, onReset, setBattedBallPaused],
  );

  const handleLaunchBackendHit = useCallback(
    async (
      body: Record<string, unknown>,
      labelId: string,
      fallbackPreset?: HitPreset,
    ) => {
      clearAllTimers();
      setBattedBallPaused(false);
      setActivePresetId(labelId);
      seqRef.current += 1;
      const launchSeq = seqRef.current;

      onSetCameraMode?.('PITCH');
      onSetCameraHold?.(false);

      const startedAt = Date.now();
      const basePreset = fallbackPreset ?? HIT_PRESETS[3];
      let battedBall: ActiveBattedBallData = buildActiveBattedBallFromPreset(basePreset, launchSeq);

      try {
        const res = await fetch(`${resolveApiBaseUrl()}/api/debug/hit`, {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            'X-Session-Id': getClientSessionId(),
          },
          body: JSON.stringify(body),
        });
        if (res.ok) {
          const json = (await res.json()) as {
            call?: string;
            pitch?: { pitch_name?: string; velocity_mph?: number } | null;
            swing?: { exit_velocity_mph?: number; launch_angle_deg?: number };
            batted_ball?: BackendDebugBattedBall;
          };
          if (seqRef.current !== launchSeq) return;
          if (json?.batted_ball && Array.isArray(json.batted_ball.samples)) {
            battedBall = buildActiveBattedBallFromBackendTrace(basePreset, json.batted_ball, launchSeq);
            const ip = json.batted_ball.intercept_point;
            if (ip && ip.length >= 2) {
              setLastIntercept({
                xFt: ip[0],
                yFt: ip[1],
                fielded: Boolean(json.batted_ball.fielded),
              });
            }
            setTelemetry({
              call: json.call ?? 'HIT',
              fieldingType: json.batted_ball.fielding_type ?? null,
              fielderId: json.batted_ball.fielder_id ?? null,
              evMph: json.swing?.exit_velocity_mph ?? basePreset.exitVelocity,
              laDeg: json.swing?.launch_angle_deg ?? json.batted_ball.launch_angle_deg,
              distanceFt: json.batted_ball.distance_ft,
              pitchLabel: json.pitch?.pitch_name
                ? `${json.pitch.pitch_name} ${json.pitch.velocity_mph ?? ''}mph`
                : undefined,
            });
          }
        }
      } catch {
        // Offline fallback: keep local preset trajectory when backend server is unreachable
      }

      if (seqRef.current !== launchSeq) return;
      scheduleBattedBallLifecycle(battedBall, startedAt);
    },
    [clearAllTimers, setBattedBallPaused, onSetCameraMode, onSetCameraHold, scheduleBattedBallLifecycle],
  );

  const handleFieldTap = useCallback(
    (event: GestureResponderEvent) => {
      const native = event.nativeEvent as GestureResponderEvent['nativeEvent'] & {
        offsetX?: number;
        offsetY?: number;
      };
      const px = typeof native.locationX === 'number' ? native.locationX : (native.offsetX ?? MINI_FIELD_SIZE / 2);
      const py = typeof native.locationY === 'number' ? native.locationY : (native.offsetY ?? MINI_FIELD_SIZE / 2);
      const target = svgPointToStatcast(px, py, MINI_FIELD_SIZE);
      setSelectedTarget(target);
      void handleLaunchBackendHit(
        {
          target_x_ft: target.xFt,
          target_y_ft: target.yFt,
          launch_angle_deg: launchAngle,
          ...(evOverride !== null ? { exit_velocity_mph: evOverride } : {}),
        },
        `target-${target.xFt}-${target.yFt}`,
      );
    },
    [launchAngle, evOverride, handleLaunchBackendHit],
  );

  const handleLaunchPreset = useCallback(
    (preset: HitPreset) => {
      void handleLaunchBackendHit(
        {
          exit_velocity_mph: preset.exitVelocity,
          launch_angle_deg: preset.launchAngle,
          spray_angle_deg: preset.sprayAngle,
        },
        preset.id,
        preset,
      );
    },
    [handleLaunchBackendHit],
  );

  const handleReset = useCallback(() => {
    clearAllTimers();
    setBattedBallPaused(false);
    setActivePresetId(null);
    onSetCameraMode?.(null);
    onSetCameraHold?.(false);
    onReset();
  }, [clearAllTimers, setBattedBallPaused, onSetCameraMode, onSetCameraHold, onReset]);

  const handleTogglePause = useCallback(() => {
    if (!activePresetId) return;

    if (!isPaused) {
      if (timer2Ref.current) {
        clearTimeout(timer2Ref.current);
        timer2Ref.current = null;
      }
      const elapsedMs = Date.now() - launchStartTimeRef.current;
      remainingMsRef.current = calculateRemainingLifecycleMs(remainingMsRef.current, elapsedMs);
      toggleBattedBallPaused();
    } else {
      launchStartTimeRef.current = Date.now();
      timer2Ref.current = setTimeout(() => {
        setActivePresetId(null);
        setBattedBallPaused(false);
        onSetCameraMode?.(null);
        onSetCameraHold?.(false);
        onReset();
      }, remainingMsRef.current);
      toggleBattedBallPaused();
    }
  }, [
    activePresetId,
    isPaused,
    toggleBattedBallPaused,
    setBattedBallPaused,
    onSetCameraMode,
    onSetCameraHold,
    onReset,
  ]);

  return (
    <View pointerEvents="box-none" style={styles.container}>
      {/* Floating Trigger Row */}
      {!isOpen && (
        <View style={styles.floatingRow}>
          {activePresetId !== null && (
            <TouchableOpacity
              style={[styles.pausePillButton, isPaused && styles.pausePillButtonActive]}
              onPress={handleTogglePause}
              activeOpacity={0.8}
            >
              <Text style={styles.pausePillIcon}>{isPaused ? '▶' : '⏸'}</Text>
              <Text style={styles.pausePillText}>{isPaused ? 'RESUME' : 'PAUSE'}</Text>
            </TouchableOpacity>
          )}
          <TouchableOpacity
            style={styles.pillButton}
            onPress={() => setIsOpen(true)}
            activeOpacity={0.8}
          >
            <Text style={styles.pillIcon}>🎯</Text>
            <Text style={styles.pillText}>TEST HITS</Text>
          </TouchableOpacity>
        </View>
      )}

      {/* Expandable Debug Panel */}
      {isOpen && (
        <View style={styles.panel}>
          <View style={styles.panelHeader}>
            <View>
              <Text style={styles.panelTitle}>🎯 Hit Debugger</Text>
              <Text style={styles.panelSubtitle}>Test camera tracking & physics</Text>
            </View>
            <TouchableOpacity
              style={styles.closeButton}
              onPress={() => setIsOpen(false)}
              activeOpacity={0.7}
            >
              <Text style={styles.closeButtonText}>✕</Text>
            </TouchableOpacity>
          </View>

          <ScrollView style={styles.presetList} showsVerticalScrollIndicator={false}>
            {/* Mini-Field Picker (Click/Tap any x,y to isolate fielding) */}
            <View style={styles.sectionHeaderRow}>
              <Text style={styles.sectionHeader}>TAP FIELD TO ISOLATE HIT</Text>
              <TouchableOpacity
                style={[styles.chipButton, showDebugZones && styles.chipButtonActive]}
                onPress={toggleDebugZones}
                activeOpacity={0.75}
              >
                <Text style={[styles.chipText, showDebugZones && styles.chipTextActive]}>
                  {showDebugZones ? 'Zones: ON' : 'Zones: OFF'}
                </Text>
              </TouchableOpacity>
            </View>
            <View style={styles.miniFieldWrap}>
              <Pressable onPress={handleFieldTap}>
                <Svg width={MINI_FIELD_SIZE} height={MINI_FIELD_SIZE}>
                  {/* Outfield wedge */}
                  {(() => {
                    const home = statcastToSvgPoint(0, 0, MINI_FIELD_SIZE);
                    const lfLine = statcastToSvgPoint(-230, 230, MINI_FIELD_SIZE);
                    const rfLine = statcastToSvgPoint(230, 230, MINI_FIELD_SIZE);
                    const cfWall = statcastToSvgPoint(0, 405, MINI_FIELD_SIZE);
                    const b1 = statcastToSvgPoint(63.6, 63.6, MINI_FIELD_SIZE);
                    const b2 = statcastToSvgPoint(0, 127.3, MINI_FIELD_SIZE);
                    const b3 = statcastToSvgPoint(-63.6, 63.6, MINI_FIELD_SIZE);
                    return (
                      <>
                        {/* Backstop & foul-territory apron */}
                        <Circle
                          cx={home.x}
                          cy={home.y}
                          r={16}
                          fill="rgba(146, 64, 14, 0.25)"
                          stroke="rgba(148, 163, 184, 0.35)"
                          strokeWidth={0.8}
                        />
                        <Path
                          d={`M ${home.x} ${home.y} L ${lfLine.x} ${lfLine.y} Q ${cfWall.x} ${cfWall.y - 24} ${rfLine.x} ${rfLine.y} Z`}
                          fill="rgba(22, 101, 52, 0.45)"
                          stroke="rgba(148, 163, 184, 0.35)"
                          strokeWidth={1}
                        />
                        {showDebugZones &&
                          FIELDING_ZONES.map((z) => {
                            const x0 = z.xMin ?? -240;
                            const x1 = z.xMax ?? 240;
                            const y0 = z.yMin ?? -30;
                            const y1 = z.yMax ?? 410;
                            const tl = statcastToSvgPoint(x0, y1, MINI_FIELD_SIZE);
                            const br = statcastToSvgPoint(x1, y0, MINI_FIELD_SIZE);
                            return (
                              <Rect
                                key={`zone-2d-${z.id}`}
                                x={tl.x}
                                y={tl.y}
                                width={Math.max(2, br.x - tl.x)}
                                height={Math.max(2, br.y - tl.y)}
                                fill={z.color}
                                fillOpacity={0.14}
                                stroke={z.color}
                                strokeOpacity={0.65}
                                strokeWidth={0.9}
                              />
                            );
                          })}
                        <Line x1={home.x} y1={home.y} x2={lfLine.x} y2={lfLine.y} stroke="rgba(255,255,255,0.28)" strokeWidth={1} />
                        <Line x1={home.x} y1={home.y} x2={rfLine.x} y2={rfLine.y} stroke="rgba(255,255,255,0.28)" strokeWidth={1} />
                        <Path
                          d={`M ${home.x} ${home.y} L ${b1.x} ${b1.y} L ${b2.x} ${b2.y} L ${b3.x} ${b3.y} Z`}
                          fill="rgba(146, 64, 14, 0.35)"
                          stroke="rgba(251, 191, 36, 0.4)"
                          strokeWidth={1}
                        />
                        {FIELDERS.map((f) => {
                          const pt = statcastToSvgPoint(f.x, f.y, MINI_FIELD_SIZE);
                          return (
                            <React.Fragment key={f.id}>
                              <Circle cx={pt.x} cy={pt.y} r={4} fill="#38bdf8" stroke="#0f172a" strokeWidth={1} />
                              <SvgText
                                x={pt.x}
                                y={pt.y - 6}
                                fill="#cbd5e1"
                                fontSize={7.5}
                                fontWeight="bold"
                                textAnchor="middle"
                              >
                                {f.id}
                              </SvgText>
                            </React.Fragment>
                          );
                        })}
                        {selectedTarget && (() => {
                          const tPt = statcastToSvgPoint(selectedTarget.xFt, selectedTarget.yFt, MINI_FIELD_SIZE);
                          return (
                            <Circle
                              cx={tPt.x}
                              cy={tPt.y}
                              r={5}
                              fill="none"
                              stroke="#facc15"
                              strokeWidth={1.6}
                            />
                          );
                        })()}
                        {lastIntercept && (() => {
                          const iPt = statcastToSvgPoint(lastIntercept.xFt, lastIntercept.yFt, MINI_FIELD_SIZE);
                          return (
                            <Circle
                              cx={iPt.x}
                              cy={iPt.y}
                              r={4}
                              fill={lastIntercept.fielded ? '#22c55e' : '#ef4444'}
                              stroke="#ffffff"
                              strokeWidth={1}
                            />
                          );
                        })()}
                      </>
                    );
                  })()}
                </Svg>
              </Pressable>
            </View>

            {/* 4 Trajectory Presets + Launch Angle Stepper */}
            <View style={styles.chipRow}>
              {FIELD_PICKER_TRAJECTORY_PRESETS.map((tp) => {
                const active = launchAngle === tp.launchAngle;
                return (
                  <TouchableOpacity
                    key={tp.id}
                    style={[styles.chipButton, active && styles.chipButtonActive]}
                    onPress={() => setLaunchAngle(tp.launchAngle)}
                    activeOpacity={0.75}
                  >
                    <Text style={[styles.chipText, active && styles.chipTextActive]}>
                      {tp.label}
                    </Text>
                  </TouchableOpacity>
                );
              })}
            </View>

            <View style={styles.laStepperRow}>
              <Text style={styles.laLabel}>LA: {launchAngle}°</Text>
              <View style={styles.laButtons}>
                {[-5, -1, 1, 5].map((delta) => (
                  <TouchableOpacity
                    key={delta}
                    style={styles.laStepBtn}
                    onPress={() => setLaunchAngle((prev) => Math.max(-15, Math.min(88, prev + delta)))}
                  >
                    <Text style={styles.laStepText}>{delta > 0 ? `+${delta}` : delta}</Text>
                  </TouchableOpacity>
                ))}
              </View>
            </View>

            <View style={styles.laStepperRow}>
              <Text style={styles.laLabel}>
                EV: {evOverride === null ? 'Auto' : `${evOverride} mph`}
              </Text>
              <View style={styles.laButtons}>
                <TouchableOpacity
                  style={[styles.laStepBtn, evOverride === null && styles.chipButtonActive]}
                  onPress={() => setEvOverride((prev) => (prev === null ? 95 : null))}
                >
                  <Text style={styles.laStepText}>{evOverride === null ? 'Auto' : 'Set Auto'}</Text>
                </TouchableOpacity>
                {[-5, -1, 1, 5].map((delta) => (
                  <TouchableOpacity
                    key={`ev-${delta}`}
                    style={styles.laStepBtn}
                    onPress={() =>
                      setEvOverride((prev) => {
                        const base = prev ?? 95;
                        return Math.max(45, Math.min(110, base + delta));
                      })
                    }
                  >
                    <Text style={styles.laStepText}>{delta > 0 ? `+${delta}` : delta}</Text>
                  </TouchableOpacity>
                ))}
              </View>
            </View>

            {/* Weighted Pitch-to-Barrel Randomizer */}
            <TouchableOpacity
              style={styles.randomBarrelBtn}
              onPress={() => void handleLaunchBackendHit({ contact_bias: 'auto' }, 'random-pitch-barrel')}
              activeOpacity={0.8}
            >
              <Text style={styles.randomBarrelText}>🎲 Random Pitch-to-Barrel</Text>
            </TouchableOpacity>

            {/* Live Solved Telemetry */}
            {telemetry && (
              <View style={styles.telemetryCard}>
                <Text style={styles.telemetryTitle}>
                  {telemetry.call} • {telemetry.fieldingType ?? 'UNFIELDED'} ({telemetry.fielderId ?? '—'})
                </Text>
                <Text style={styles.telemetrySub}>
                  {telemetry.evMph} mph • {telemetry.laDeg}° LA • {telemetry.distanceFt} ft
                  {telemetry.pitchLabel ? ` • ${telemetry.pitchLabel}` : ''}
                </Text>
              </View>
            )}

            <Text style={[styles.sectionHeader, { marginTop: 8 }]}>QUICK PRESETS</Text>
            {HIT_PRESETS.map((preset) => {
              const badge = categoryBadge(preset.category);
              const isSelected = activePresetId === preset.id;
              return (
                <TouchableOpacity
                  key={preset.id}
                  style={[styles.presetCard, isSelected && styles.presetCardActive]}
                  onPress={() => handleLaunchPreset(preset)}
                  activeOpacity={0.75}
                >
                  <View style={styles.presetCardHeader}>
                    <Text style={styles.presetName}>{preset.name}</Text>
                    <View style={[styles.badge, { backgroundColor: badge.bg }]}>
                      <Text style={[styles.badgeText, { color: badge.color }]}>
                        {badge.label}
                      </Text>
                    </View>
                  </View>

                  <Text style={styles.presetMetrics}>
                    {preset.exitVelocity} mph • {preset.launchAngle}° LA • {preset.hangTime}s flight
                  </Text>

                  <Text style={styles.presetDesc} numberOfLines={2}>
                    {preset.description}
                  </Text>
                </TouchableOpacity>
              );
            })}
          </ScrollView>

          <View style={styles.panelFooter}>
            {activePresetId !== null && (
              <TouchableOpacity
                style={[styles.pauseButton, isPaused && styles.pauseButtonActive]}
                onPress={handleTogglePause}
                activeOpacity={0.75}
              >
                <Text style={styles.pauseButtonText}>
                  {isPaused ? '▶ Resume Flight' : '⏸ Pause Flight'}
                </Text>
              </TouchableOpacity>
            )}
            <TouchableOpacity
              style={styles.resetButton}
              onPress={handleReset}
              activeOpacity={0.75}
            >
              <Text style={styles.resetButtonText}>↺ Reset Camera & Ball</Text>
            </TouchableOpacity>
          </View>
        </View>
      )}
    </View>
  );
});

const styles = StyleSheet.create({
  container: {
    position: 'absolute',
    top: 60,
    right: 12,
    zIndex: 9999,
  },
  floatingRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
  },
  pausePillButton: {
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: 'rgba(15, 23, 42, 0.88)',
    borderWidth: 1.5,
    borderColor: '#f59e0b',
    borderRadius: 20,
    paddingHorizontal: 12,
    paddingVertical: 7,
    shadowColor: '#000',
    shadowOffset: { width: 0, height: 2 },
    shadowOpacity: 0.35,
    shadowRadius: 4,
    elevation: 5,
  },
  pausePillButtonActive: {
    borderColor: '#10b981',
    backgroundColor: 'rgba(16, 185, 129, 0.2)',
  },
  pausePillIcon: {
    fontSize: 12,
    marginRight: 5,
    color: '#f59e0b',
  },
  pausePillText: {
    color: '#f59e0b',
    fontSize: 12,
    fontWeight: '800',
    letterSpacing: 0.6,
  },
  pauseButton: {
    backgroundColor: 'rgba(245, 158, 11, 0.2)',
    borderWidth: 1,
    borderColor: 'rgba(245, 158, 11, 0.6)',
    borderRadius: 8,
    paddingVertical: 8,
    alignItems: 'center',
    marginBottom: 8,
  },
  pauseButtonActive: {
    backgroundColor: 'rgba(16, 185, 129, 0.2)',
    borderColor: 'rgba(16, 185, 129, 0.6)',
  },
  pauseButtonText: {
    color: '#fbbf24',
    fontSize: 11,
    fontWeight: '700',
  },
  pillButton: {
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: 'rgba(15, 23, 42, 0.88)',
    borderWidth: 1.5,
    borderColor: '#38bdf8',
    borderRadius: 20,
    paddingHorizontal: 12,
    paddingVertical: 7,
    shadowColor: '#000',
    shadowOffset: { width: 0, height: 2 },
    shadowOpacity: 0.35,
    shadowRadius: 4,
    elevation: 5,
  },
  pillIcon: {
    fontSize: 14,
    marginRight: 6,
  },
  pillText: {
    color: '#38bdf8',
    fontSize: 12,
    fontWeight: '800',
    letterSpacing: 0.6,
  },
  panel: {
    width: 290,
    maxHeight: 460,
    backgroundColor: 'rgba(15, 23, 42, 0.94)',
    borderWidth: 1.5,
    borderColor: 'rgba(56, 189, 248, 0.5)',
    borderRadius: 14,
    padding: 12,
    shadowColor: '#000',
    shadowOffset: { width: 0, height: 4 },
    shadowOpacity: 0.5,
    shadowRadius: 8,
    elevation: 8,
  },
  panelHeader: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'flex-start',
    marginBottom: 10,
    paddingBottom: 8,
    borderBottomWidth: 1,
    borderBottomColor: 'rgba(255, 255, 255, 0.1)',
  },
  panelTitle: {
    color: '#ffffff',
    fontSize: 14,
    fontWeight: '800',
    letterSpacing: 0.3,
  },
  panelSubtitle: {
    color: '#94a3b8',
    fontSize: 11,
    marginTop: 2,
  },
  closeButton: {
    paddingHorizontal: 8,
    paddingVertical: 4,
    borderRadius: 6,
    backgroundColor: 'rgba(255, 255, 255, 0.08)',
  },
  closeButtonText: {
    color: '#cbd5e1',
    fontSize: 12,
    fontWeight: 'bold',
  },
  presetList: {
    maxHeight: 320,
  },
  presetCard: {
    backgroundColor: 'rgba(30, 41, 59, 0.75)',
    borderWidth: 1,
    borderColor: 'rgba(255, 255, 255, 0.08)',
    borderRadius: 8,
    padding: 9,
    marginBottom: 8,
  },
  presetCardActive: {
    borderColor: '#38bdf8',
    backgroundColor: 'rgba(56, 189, 248, 0.15)',
  },
  presetCardHeader: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    marginBottom: 4,
  },
  presetName: {
    color: '#f8fafc',
    fontSize: 12,
    fontWeight: '700',
    flex: 1,
  },
  badge: {
    paddingHorizontal: 6,
    paddingVertical: 2,
    borderRadius: 4,
    marginLeft: 6,
  },
  badgeText: {
    fontSize: 9,
    fontWeight: '800',
    letterSpacing: 0.4,
  },
  presetMetrics: {
    color: '#94a3b8',
    fontSize: 11,
    fontWeight: '600',
    marginBottom: 3,
  },
  presetDesc: {
    color: '#cbd5e1',
    fontSize: 10,
    lineHeight: 14,
  },
  panelFooter: {
    marginTop: 8,
    paddingTop: 8,
    borderTopWidth: 1,
    borderTopColor: 'rgba(255, 255, 255, 0.1)',
  },
  resetButton: {
    backgroundColor: 'rgba(239, 68, 68, 0.2)',
    borderWidth: 1,
    borderColor: 'rgba(239, 68, 68, 0.5)',
    borderRadius: 8,
    paddingVertical: 8,
    alignItems: 'center',
  },
  resetButtonText: {
    color: '#fca5a5',
    fontSize: 11,
    fontWeight: '700',
  },
  sectionHeaderRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    marginBottom: 6,
  },
  sectionHeader: {
    color: '#94a3b8',
    fontSize: 9,
    fontWeight: '800',
    letterSpacing: 0.7,
    marginBottom: 6,
  },
  miniFieldWrap: {
    alignItems: 'center',
    backgroundColor: 'rgba(2, 6, 23, 0.65)',
    borderRadius: 8,
    borderWidth: 1,
    borderColor: 'rgba(148, 163, 184, 0.25)',
    marginBottom: 8,
    overflow: 'hidden',
  },
  chipRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: 5,
    marginBottom: 8,
  },
  chipButton: {
    backgroundColor: 'rgba(30, 41, 59, 0.9)',
    borderWidth: 1,
    borderColor: 'rgba(148, 163, 184, 0.25)',
    borderRadius: 6,
    paddingHorizontal: 7,
    paddingVertical: 4,
  },
  chipButtonActive: {
    backgroundColor: 'rgba(56, 189, 248, 0.22)',
    borderColor: '#38bdf8',
  },
  chipText: {
    color: '#cbd5e1',
    fontSize: 10,
    fontWeight: '700',
  },
  chipTextActive: {
    color: '#e0f2fe',
  },
  laStepperRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    marginBottom: 8,
  },
  laLabel: {
    color: '#e2e8f0',
    fontSize: 11,
    fontWeight: '700',
  },
  laButtons: {
    flexDirection: 'row',
    gap: 4,
  },
  laStepBtn: {
    backgroundColor: 'rgba(51, 65, 85, 0.8)',
    borderRadius: 5,
    paddingHorizontal: 7,
    paddingVertical: 3,
  },
  laStepText: {
    color: '#f8fafc',
    fontSize: 10,
    fontWeight: '700',
  },
  randomBarrelBtn: {
    backgroundColor: 'rgba(168, 85, 247, 0.22)',
    borderWidth: 1,
    borderColor: 'rgba(168, 85, 247, 0.55)',
    borderRadius: 8,
    paddingVertical: 7,
    alignItems: 'center',
    marginBottom: 8,
  },
  randomBarrelText: {
    color: '#e9d5ff',
    fontSize: 11,
    fontWeight: '800',
  },
  telemetryCard: {
    backgroundColor: 'rgba(15, 23, 42, 0.85)',
    borderWidth: 1,
    borderColor: 'rgba(56, 189, 248, 0.35)',
    borderRadius: 7,
    padding: 7,
    marginBottom: 6,
  },
  telemetryTitle: {
    color: '#f8fafc',
    fontSize: 11,
    fontWeight: '800',
  },
  telemetrySub: {
    color: '#94a3b8',
    fontSize: 10,
    fontWeight: '600',
    marginTop: 2,
  },
});
