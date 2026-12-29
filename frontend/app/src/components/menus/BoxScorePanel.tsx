import React from 'react';
import { View, Text, ScrollView, StyleSheet } from 'react-native';
import { useGameStore } from '../../store/gameStore';
import { Colors } from '../../theme/colors';
import type { BoxScoreBatterLine, BoxScorePitcherLine, TeamBoxScore } from '../../types/api';
import { buildBoxScoreModel } from './boxScoreModel';

function BatterRow({ line }: { line: BoxScoreBatterLine }) {
  return (
    <View style={styles.tableRow}>
      <Text style={styles.orderCell}>{line.batting_order}</Text>
      <View style={styles.nameCell}>
        <Text style={styles.playerName} numberOfLines={1}>
          {line.name}
        </Text>
        <Text style={styles.playerMeta}>
          #{line.jersey_number} • {line.position}
        </Text>
      </View>
      <Text style={styles.statCell}>{line.at_bats}</Text>
      <Text style={styles.statCell}>{line.runs}</Text>
      <Text style={styles.statCell}>{line.hits}</Text>
      <Text style={styles.statCell}>{line.rbis}</Text>
      <Text style={styles.statCell}>{line.home_runs}</Text>
      <Text style={styles.statCell}>{line.grounded_into_double_play}</Text>
    </View>
  );
}

function PitcherRow({ line }: { line: BoxScorePitcherLine }) {
  return (
    <View style={styles.tableRow}>
      <View style={styles.nameCell}>
        <Text style={styles.playerName} numberOfLines={1}>
          {line.name}
        </Text>
        <Text style={styles.playerMeta}>
          #{line.jersey_number} • {line.position}
        </Text>
      </View>
      <Text style={styles.statCell}>{line.pitches_thrown}</Text>
      <Text style={styles.statCell}>{line.strikeouts}</Text>
      <Text style={styles.statCell}>{line.walks}</Text>
      <Text style={styles.statCell}>{line.hits_allowed}</Text>
      <Text style={styles.statCell}>{line.runs_allowed}</Text>
    </View>
  );
}

function TeamSection({ team }: { team: TeamBoxScore }) {
  return (
    <View style={styles.teamSection}>
      <View style={styles.teamHeader}>
        <Text style={styles.teamName}>{team.team_name}</Text>
        <Text style={styles.teamTotals}>
          R {team.runs} · H {team.hits}
        </Text>
      </View>

      <Text style={styles.sectionLabel}>BATTING</Text>
      {team.batters.length === 0 ? (
        <Text style={styles.emptyText}>No batting data yet.</Text>
      ) : (
        <View style={styles.table}>
          <View style={[styles.tableRow, styles.tableHeaderRow]}>
            <Text style={[styles.orderCell, styles.tableHeaderText]}>#</Text>
            <Text style={[styles.nameCell, styles.tableHeaderText]}>BATTER</Text>
            <Text style={[styles.statCell, styles.tableHeaderText]}>AB</Text>
            <Text style={[styles.statCell, styles.tableHeaderText]}>R</Text>
            <Text style={[styles.statCell, styles.tableHeaderText]}>H</Text>
            <Text style={[styles.statCell, styles.tableHeaderText]}>RBI</Text>
            <Text style={[styles.statCell, styles.tableHeaderText]}>HR</Text>
            <Text style={[styles.statCell, styles.tableHeaderText]}>GIDP</Text>
          </View>
          {team.batters.map((line) => (
            <BatterRow key={`${line.id}-${line.batting_order}`} line={line} />
          ))}
        </View>
      )}

      <Text style={[styles.sectionLabel, styles.pitchingLabel]}>PITCHING</Text>
      {team.pitchers.length === 0 ? (
        <Text style={styles.emptyText}>No pitching data yet.</Text>
      ) : (
        <View style={styles.table}>
          <View style={[styles.tableRow, styles.tableHeaderRow]}>
            <Text style={[styles.nameCell, styles.tableHeaderText]}>PITCHER</Text>
            <Text style={[styles.statCell, styles.tableHeaderText]}>P</Text>
            <Text style={[styles.statCell, styles.tableHeaderText]}>SO</Text>
            <Text style={[styles.statCell, styles.tableHeaderText]}>BB</Text>
            <Text style={[styles.statCell, styles.tableHeaderText]}>H</Text>
            <Text style={[styles.statCell, styles.tableHeaderText]}>R</Text>
          </View>
          {team.pitchers.map((line) => (
            <PitcherRow key={`${line.id}-${line.name}`} line={line} />
          ))}
        </View>
      )}
    </View>
  );
}

/**
 * Box Score content for the grouped Settings & Controls modal.
 * Uses the backend's box_score payload with a live fallback for older payloads.
 */
export function BoxScorePanel() {
  const { gameState, lineups } = useGameStore();
  const boxScore = buildBoxScoreModel(gameState, lineups);

  if (!gameState || !boxScore) {
    return (
      <View style={styles.emptyBox}>
        <Text style={styles.emptyText}>No box score available yet.</Text>
      </View>
    );
  }

  const half = gameState.top_bottom === 'BOT' ? 'BOT' : 'TOP';
  const status = gameState.game_over
    ? 'FINAL'
    : `${half} ${gameState.inning} • ${gameState.outs} OUT${gameState.outs === 1 ? '' : 'S'} • COUNT ${gameState.balls}-${gameState.strikes}`;

  return (
    <ScrollView
      style={styles.body}
      contentContainerStyle={styles.bodyContent}
      showsVerticalScrollIndicator={false}
      nestedScrollEnabled
    >
      <View style={styles.scoreStrip}>
        <View style={styles.scoreSide}>
          <Text style={styles.scoreTeam}>{boxScore.away.team_name}</Text>
          <Text style={styles.scoreValue}>{boxScore.away.runs}</Text>
        </View>
        <View style={styles.scoreStatusWrap}>
          <Text style={styles.scoreStatus}>{status}</Text>
        </View>
        <View style={[styles.scoreSide, styles.scoreSideHome]}>
          <Text style={styles.scoreTeam}>{boxScore.home.team_name}</Text>
          <Text style={styles.scoreValue}>{boxScore.home.runs}</Text>
        </View>
      </View>

      <TeamSection team={boxScore.away} />
      <TeamSection team={boxScore.home} />
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  body: {
    flexShrink: 1,
  },
  bodyContent: {
    gap: 10,
    paddingBottom: 6,
  },
  emptyBox: {
    backgroundColor: Colors.bgInput,
    borderRadius: 10,
    padding: 24,
    alignItems: 'center',
  },
  emptyText: {
    color: Colors.textMuted,
    fontSize: 12,
  },
  scoreStrip: {
    flexDirection: 'row',
    alignItems: 'stretch',
    backgroundColor: Colors.bgCard,
    borderRadius: 10,
    borderWidth: 1,
    borderColor: Colors.borderPrimary,
    overflow: 'hidden',
  },
  scoreSide: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    paddingVertical: 10,
    paddingHorizontal: 6,
    gap: 2,
  },
  scoreSideHome: {
    backgroundColor: 'rgba(255, 179, 0, 0.08)',
  },
  scoreTeam: {
    fontSize: 10,
    fontWeight: '800',
    color: Colors.textSecondary,
    textAlign: 'center',
  },
  scoreValue: {
    fontSize: 24,
    fontWeight: '900',
    color: '#FFF',
    fontVariant: ['tabular-nums'],
  },
  scoreStatusWrap: {
    justifyContent: 'center',
    paddingHorizontal: 8,
    borderLeftWidth: 1,
    borderRightWidth: 1,
    borderColor: Colors.borderPrimary,
    maxWidth: 140,
  },
  scoreStatus: {
    fontSize: 9,
    fontWeight: '700',
    color: Colors.amberLight,
    textAlign: 'center',
    letterSpacing: 0.5,
  },
  teamSection: {
    backgroundColor: Colors.bgCard,
    borderRadius: 10,
    borderWidth: 1,
    borderColor: Colors.borderPrimary,
    padding: 10,
    gap: 6,
  },
  teamHeader: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
  },
  teamName: {
    fontSize: 12,
    fontWeight: '900',
    color: '#FFF',
  },
  teamTotals: {
    fontSize: 10,
    fontWeight: '700',
    color: Colors.amberLight,
    fontVariant: ['tabular-nums'],
  },
  sectionLabel: {
    fontSize: 9,
    fontWeight: '800',
    color: Colors.textSecondary,
    letterSpacing: 1.0,
    marginTop: 2,
  },
  pitchingLabel: {
    marginTop: 6,
  },
  table: {
    gap: 2,
  },
  tableRow: {
    flexDirection: 'row',
    alignItems: 'center',
    paddingVertical: 4,
    paddingHorizontal: 4,
    borderRadius: 4,
    backgroundColor: Colors.bgListItem,
  },
  tableHeaderRow: {
    backgroundColor: Colors.bgInput,
  },
  tableHeaderText: {
    color: Colors.textMuted,
    fontSize: 9,
    fontWeight: '800',
    letterSpacing: 0.4,
  },
  orderCell: {
    width: 22,
    textAlign: 'center',
    fontSize: 10,
    fontWeight: '800',
    color: Colors.amberLight,
  },
  nameCell: {
    flex: 1,
    paddingHorizontal: 4,
  },
  playerName: {
    fontSize: 11,
    fontWeight: '700',
    color: '#FFF',
  },
  playerMeta: {
    fontSize: 9,
    color: Colors.textSecondary,
  },
  statCell: {
    width: 24,
    textAlign: 'center',
    fontSize: 10,
    fontWeight: '700',
    color: Colors.textPrimary,
    fontVariant: ['tabular-nums'],
  },
});
