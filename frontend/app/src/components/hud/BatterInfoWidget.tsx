import React from 'react';
import { View, Text, StyleSheet } from 'react-native';
import type { BatterInfo } from '../../types/api';
import { Colors } from '../../theme/colors';

function getRatingColor(value: number): string {
  if (value >= 90) return '#F59E0B';
  if (value >= 75) return '#10B981';
  if (value >= 60) return '#3B82F6';
  return '#EF4444';
}

function clampRating(value: number): number {
  return Math.max(0, Math.min(100, value));
}

function RatingMeter({ label, value }: { label: string; value: number }) {
  const clamped = clampRating(value);
  const color = getRatingColor(clamped);
  return (
    <View style={styles.meterContainer}>
      <View style={styles.meterLabelRow}>
        <Text style={styles.meterLabel} numberOfLines={1}>
          {label}
        </Text>
        <Text style={[styles.meterValue, { color }]}>{Math.round(clamped)}</Text>
      </View>
      <View style={styles.meterTrack}>
        <View
          style={[
            styles.meterFill,
            { width: `${clamped}%`, backgroundColor: color },
          ]}
        />
      </View>
    </View>
  );
}

export function BatterMetersSection({ batter }: { batter: BatterInfo }) {
  return (
    <View style={styles.metersSection}>
      <Text style={styles.batterName} numberOfLines={1}>
        {batter.name}
      </Text>
      <View style={styles.metersRow}>
        <RatingMeter label="POWER" value={batter.power} />
        <RatingMeter label="CONTACT" value={batter.contact} />
        <RatingMeter label="VISION" value={batter.vision} />
      </View>
    </View>
  );
}

function formatHandedness(handedness: BatterInfo['handedness']): string {
  if (handedness === 'S') return 'SWITCH';
  if (handedness === 'L') return 'LEFT';
  if (handedness === 'R') return 'RIGHT';
  return '—';
}

export function BatterInfoPanel({ batter }: { batter: BatterInfo }) {
  const stats = batter.stats;
  const statLine = `${stats?.hits ?? 0}-${stats?.at_bats ?? 0}, ${stats?.home_runs ?? 0} HR, ${stats?.rbis ?? 0} RBI`;

  return (
    <View style={styles.panel} accessibilityLabel="Batter info">
      <Text style={styles.panelTitle}>BATTER INFO</Text>
      <Text style={styles.metaLine} numberOfLines={1}>
        #{batter.jersey_number} • {batter.position} • {batter.team}
      </Text>
      <View style={styles.ratingsRow}>
        <RatingCell label="POWER" value={batter.power} />
        <RatingCell label="CONTACT" value={batter.contact} />
        <RatingCell label="VISION" value={batter.vision} />
      </View>
      <Text style={styles.metaLine} numberOfLines={1}>
        BATS {formatHandedness(batter.handedness)} • {statLine}
      </Text>
      {batter.traits.length > 0 ? (
        <View style={styles.traitsRow}>
          {batter.traits.map((trait) => (
            <Text key={trait} style={styles.traitText} numberOfLines={1}>
              ★ {trait}
            </Text>
          ))}
        </View>
      ) : null}
    </View>
  );
}

function RatingCell({ label, value }: { label: string; value: number }) {
  const clamped = clampRating(value);
  return (
    <View style={styles.ratingCell}>
      <Text style={styles.cellLabel} numberOfLines={1}>
        {label}
      </Text>
      <Text style={[styles.cellValue, { color: getRatingColor(clamped) }]}>
        {Math.round(clamped)}
      </Text>
    </View>
  );
}

const styles = StyleSheet.create({
  metersSection: {
    width: '100%',
    gap: 12,
  },
  batterName: {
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
  meterContainer: {
    flex: 1,
    gap: 4,
    minWidth: 0,
  },
  meterLabelRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    gap: 3,
  },
  meterLabel: {
    fontSize: 10,
    fontWeight: '700',
    color: Colors.textSecondary,
    letterSpacing: 0.3,
    flexShrink: 1,
  },
  meterValue: {
    fontSize: 11,
    fontWeight: '800',
    fontVariant: ['tabular-nums'],
    flexShrink: 0,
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
  panel: {
    borderWidth: 1,
    borderColor: 'rgba(255, 255, 255, 0.14)',
    borderRadius: 8,
    backgroundColor: 'transparent',
    paddingHorizontal: 8,
    paddingVertical: 6,
    gap: 4,
  },
  panelTitle: {
    fontSize: 9.5,
    fontWeight: '800',
    letterSpacing: 0.8,
    color: Colors.textSecondary,
  },
  metaLine: {
    fontSize: 10.5,
    fontWeight: '600',
    color: Colors.textSecondary,
    fontVariant: ['tabular-nums'],
  },
  ratingsRow: {
    flexDirection: 'row',
    gap: 8,
  },
  ratingCell: {
    flex: 1,
    minWidth: 0,
  },
  cellLabel: {
    fontSize: 9,
    fontWeight: '800',
    letterSpacing: 0.3,
    color: Colors.textMuted,
  },
  cellValue: {
    fontSize: 15,
    fontWeight: '900',
    fontVariant: ['tabular-nums'],
  },
  traitsRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: 6,
  },
  traitText: {
    fontSize: 9,
    fontWeight: '700',
    color: Colors.textPrimary,
    flexShrink: 1,
  },
});
