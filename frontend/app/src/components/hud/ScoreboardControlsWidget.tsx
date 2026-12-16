import React from 'react';
import { View, Text, TouchableOpacity, StyleSheet } from 'react-native';
import type {
  GameState,
  PitchResultType,
  ResolvedPitchDetails,
  TeamLineup,
} from '../../types/api';
import { ScorebugWidget } from './ScorebugWidget';
import { formatGameOverSummary } from './gameOverState';
import { Colors } from '../../theme/colors';
import type { ControlMode } from '../../store/gameStore';
import type { GameCameraMode } from '../camera';

interface ScoreboardControlsWidgetProps {
  gameState: GameState | null;
  lineups?: TeamLineup[];
  latestPitch?: ResolvedPitchDetails | null;
  onOpenSettings?: () => void;
  activeSeed?: number | null;
  controlMode?: ControlMode;
  onOpenBattingDrill?: () => void;
  cameraMode?: GameCameraMode;
  onToggleCameraMode?: () => void;
  onOpenTeamSelection?: () => void;
  onOpenPlayerCard?: () => void;
  onNewGame?: () => void;
}

/**
 * Core UI Component 3: Scoreboard & Game Controls
 * Stadium ticker and settings.
 *
 * Ported from ScoreboardControlsWidget.kt.
 */
export function ScoreboardControlsWidget({
  gameState,
  lineups = [],
  latestPitch,
  onOpenSettings,
  activeSeed = null,
  controlMode,
  onOpenBattingDrill,
  cameraMode = 'PITCH',
  onToggleCameraMode,
  onOpenTeamSelection,
  onOpenPlayerCard,
  onNewGame,
}: ScoreboardControlsWidgetProps) {
  const gameOver = gameState?.game_over ?? false;
  const gameOverSummary = gameOver ? formatGameOverSummary(gameState) : null;
  const resultColor = latestPitch
    ? pitchResultColor(latestPitch.pitch_result)
    : Colors.textMuted;

  return (
    <View style={styles.container}>
      {/* Top row: settings, mode chips, and camera switcher */}
      <View style={styles.headerRow}>
        {onToggleCameraMode ? (
          <TouchableOpacity
            onPress={onToggleCameraMode}
            style={[
              styles.cameraBtn,
              cameraMode === 'BIRDSEYE' && styles.cameraBtnBirdseye,
            ]}
            activeOpacity={0.75}
            accessibilityRole="button"
            accessibilityLabel={`Current view: ${cameraMode === 'BIRDSEYE' ? "Bird's eye" : 'Batter'}. Tap to switch camera.`}
          >
            <Text
              style={[
                styles.cameraBtnText,
                cameraMode === 'BIRDSEYE' && styles.cameraBtnBirdseyeText,
              ]}
              numberOfLines={1}
            >
              {cameraMode === 'BIRDSEYE' ? "🦅 CAM: BIRD'S EYE" : '🎥 CAM: BATTER'}
            </Text>
          </TouchableOpacity>
        ) : (
          <View />
        )}

        <View style={styles.headerActions}>
          {onOpenTeamSelection && (
            <TouchableOpacity
              onPress={onOpenTeamSelection}
              style={styles.teamSelectionBtn}
              activeOpacity={0.75}
              accessibilityLabel="Select teams and start game"
            >
              <Text style={styles.teamSelectionBtnText}>⚾ TEAMS</Text>
            </TouchableOpacity>
          )}
          {onOpenSettings && (
            <TouchableOpacity
              onPress={onOpenSettings}
              style={styles.settingsBtn}
              activeOpacity={0.75}
              accessibilityLabel="Open settings menu"
            >
              <Text style={styles.settingsBtnText}>⚙️ SETTINGS</Text>
            </TouchableOpacity>
          )}
          {controlMode === 'BATTING' && (
            <TouchableOpacity
              style={styles.battingChip}
              onPress={onOpenBattingDrill}
              activeOpacity={0.75}
            >
              <Text style={styles.battingChipText} numberOfLines={1}>
                🏏 BATTING
              </Text>
            </TouchableOpacity>
          )}
          {activeSeed !== null && (
            <View style={styles.seedChip}>
              <Text style={styles.seedChipText} numberOfLines={1}>
                🌱 SEED {activeSeed}
              </Text>
            </View>
          )}
        </View>
      </View>

      {/* Broadcast Scorebug */}
      <ScorebugWidget
        gameState={gameState}
        lineups={lineups}
        onOpenPlayerCard={onOpenPlayerCard}
      />

      {/* Latest pitch result */}
      {latestPitch && (
        <View style={[styles.resultRow, { borderColor: `${resultColor}66` }]}>
          <View style={styles.resultHeader}>
            <View style={[styles.resultDot, { backgroundColor: resultColor }]} />
            <Text style={[styles.resultLabel, { color: resultColor }]} numberOfLines={1}>
              {latestPitch.pitch_result.replace(/_/g, ' ')}
            </Text>
          </View>
          <Text style={styles.resultMeta} numberOfLines={1}>
            {latestPitch.pitch_name} • {latestPitch.velocity_mph} mph
          </Text>
        </View>
      )}

      {/* Game Over / Inactive Status */}
      {gameOver && gameOverSummary && (
        <View style={styles.gameOverBanner}>
          <Text style={styles.gameOverText}>
            FINAL • {gameOverSummary.winnerText}
          </Text>
          <Text style={styles.gameOverScoreText}>
            {gameOverSummary.scoreLine}
          </Text>
          <View style={styles.gameOverActions}>
            {onNewGame && (
              <TouchableOpacity
                onPress={onNewGame}
                style={styles.newGameBtn}
                accessibilityRole="button"
                accessibilityLabel="Start new game"
              >
                <Text style={styles.newGameBtnText}>NEW GAME</Text>
              </TouchableOpacity>
            )}
            {onOpenTeamSelection && (
              <TouchableOpacity
                onPress={onOpenTeamSelection}
                style={styles.gameOverTeamsBtn}
                accessibilityRole="button"
                accessibilityLabel="Choose teams for new game"
              >
                <Text style={styles.gameOverTeamsBtnText}>SELECT TEAMS</Text>
              </TouchableOpacity>
            )}
          </View>
        </View>
      )}
      {!gameState && (
        <View style={styles.inactiveBox}>
          <Text style={styles.inactiveText}>Game Inactive – Press Reset to Initialize</Text>
        </View>
      )}
    </View>
  );
}

function pitchResultColor(result: PitchResultType): string {
  switch (result) {
    case 'HOME_RUN':
      return Colors.red;
    case 'DOUBLE':
    case 'TRIPLE':
      return Colors.redLight;
    case 'SINGLE':
      return Colors.green;
    case 'SWINGING_STRIKE':
      return '#FF9100';
    case 'CALLED_STRIKE':
      return Colors.amber;
    case 'FOUL':
      return '#FFEA00';
    case 'BALL':
      return Colors.greenDark;
    case 'IN_PLAY_OUT':
      return Colors.textMuted;
    case 'HIT_BY_PITCH':
      return '#AB47BC';
    default:
      return Colors.textMuted;
  }
}

// ─── Styles ──────────────────────────────────────────────────────────────────

const styles = StyleSheet.create({
  container: {
    minHeight: 150,
    backgroundColor: 'transparent',
    borderRadius: 12,
    borderWidth: 0,
    padding: 10,
    gap: 6,
  },
  headerRow: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' },
  headerActions: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  cameraBtn: {
    backgroundColor: Colors.bgInput,
    borderRadius: 6,
    borderWidth: 1,
    borderColor: Colors.borderSecondary,
    paddingHorizontal: 8,
    paddingVertical: 4,
  },
  cameraBtnBirdseye: {
    backgroundColor: 'rgba(6, 182, 212, 0.16)',
    borderColor: '#06B6D4',
  },
  cameraBtnText: {
    fontSize: 9,
    fontWeight: '800',
    color: Colors.textPrimary,
    letterSpacing: 0.5,
  },
  cameraBtnBirdseyeText: {
    color: '#67E8F9',
  },
  settingsBtn: {
    backgroundColor: Colors.bgInput,
    borderRadius: 6,
    borderWidth: 1,
    borderColor: Colors.borderSecondary,
    paddingHorizontal: 8,
    paddingVertical: 4,
  },
  settingsBtnText: { fontSize: 9, fontWeight: '800', color: Colors.textPrimary, letterSpacing: 0.5 },
  teamSelectionBtn: {
    backgroundColor: 'rgba(0, 230, 118, 0.15)',
    borderRadius: 6,
    borderWidth: 1,
    borderColor: Colors.greenDark,
    paddingHorizontal: 8,
    paddingVertical: 4,
  },
  teamSelectionBtnText: { fontSize: 9, fontWeight: '900', color: Colors.greenLight, letterSpacing: 0.5 },
  seedChip: {
    maxWidth: 150,
    backgroundColor: 'rgba(6, 182, 212, 0.15)',
    borderWidth: 1,
    borderColor: '#06B6D4',
    borderRadius: 6,
    paddingHorizontal: 6,
    paddingVertical: 3,
  },
  seedChipText: { fontSize: 9, fontWeight: '800', color: '#67E8F9' },
  battingChip: {
    backgroundColor: 'rgba(255, 179, 0, 0.16)',
    borderWidth: 1,
    borderColor: '#FFB300',
    borderRadius: 6,
    paddingHorizontal: 6,
    paddingVertical: 3,
  },
  battingChipText: { fontSize: 9, fontWeight: '900', color: '#FFD54F' },
  resultRow: {
    alignSelf: 'flex-start',
    maxWidth: 280,
    borderWidth: 1,
    borderRadius: 6,
    backgroundColor: Colors.bgInput,
    paddingHorizontal: 8,
    paddingVertical: 4,
    gap: 2,
  },
  resultHeader: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
  },
  resultDot: { width: 8, height: 8, borderRadius: 4 },
  resultLabel: { fontSize: 10, fontWeight: '900', letterSpacing: 0.4 },
  resultMeta: { fontSize: 10, color: Colors.textSecondary },
  inactiveBox: { backgroundColor: Colors.bgInput, borderRadius: 8, height: 44, alignItems: 'center', justifyContent: 'center' },
  inactiveText: { color: Colors.textMuted, fontSize: 12 },
  gameOverBanner: {
    backgroundColor: 'rgba(15, 23, 42, 0.92)',
    borderRadius: 10,
    borderWidth: 1,
    borderColor: '#EF4444',
    paddingHorizontal: 12,
    paddingVertical: 10,
    alignItems: 'center',
    justifyContent: 'center',
    gap: 6,
    maxWidth: 280,
  },
  gameOverText: { color: '#F87171', fontSize: 11, fontWeight: '900', letterSpacing: 0.8, textAlign: 'center' },
  gameOverScoreText: { color: Colors.textPrimary, fontSize: 12, fontWeight: '800', textAlign: 'center' },
  gameOverActions: { flexDirection: 'row', alignItems: 'center', gap: 8, marginTop: 2 },
  newGameBtn: {
    backgroundColor: Colors.green,
    borderRadius: 6,
    paddingHorizontal: 12,
    paddingVertical: 6,
  },
  newGameBtnText: { color: '#052E16', fontSize: 10, fontWeight: '900', letterSpacing: 0.6 },
  gameOverTeamsBtn: {
    backgroundColor: Colors.bgInput,
    borderRadius: 6,
    borderWidth: 1,
    borderColor: Colors.borderSecondary,
    paddingHorizontal: 10,
    paddingVertical: 6,
  },
  gameOverTeamsBtnText: { color: Colors.textPrimary, fontSize: 10, fontWeight: '800', letterSpacing: 0.5 },
});
