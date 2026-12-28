import React, { useEffect, useState } from 'react';
import {
  View,
  Text,
  Modal,
  Platform,
  TouchableOpacity,
  ScrollView,
  ActivityIndicator,
  StyleSheet,
} from 'react-native';
import { useGameStore } from '../../store/gameStore';
import { Colors } from '../../theme/colors';
import { LineupPanel } from './LineupDialogWidget';
import { RotationBullpenPanel } from './RotationBullpenDialogWidget';
import { PitchFeedPanel } from './PitchFeedModal';
import { StrategyPanel } from './StrategyMenuModal';
import { TrajectoryPanel } from './PitchTrajectoryModal';
import { BoxScorePanel } from './BoxScorePanel';
import {
  RESET_GAME_ACTIONS,
  SETTINGS_MENU_GROUPS,
  SHOW_BATTING_PRACTICE,
  type SettingsGroupId,
  type SettingsMenuGroup,
  type SettingsPanelId,
} from './settingsMenuModel';

const ACCENT_BY_KEY: Record<SettingsMenuGroup['accentKey'], string> = {
  amber: Colors.amber,
  blue: Colors.blue,
  cyan: Colors.cyan,
  redLight: Colors.redLight,
};

function groupChildren(group: SettingsMenuGroup) {
  return group.tabs;
}

/**
 * SettingsMenuModal — clean inline tree for game controls and management screens.
 *
 * Parent rows expand to reveal indented child links (no subtitle paths or tab
 * bars); clicking a child renders that panel inline below the list. Reset Game
 * expands directly into a confirmation with Restart Current / New Matchup.
 * Batting Practice remains in code behind SHOW_BATTING_PRACTICE and existing
 * store/modal plumbing remains mounted.
 */
export function SettingsMenuModal() {
  const {
    isSettingsMenuOpen,
    toggleSettingsMenu,
    resetGame,
    toggleTeamSelection,
    gamedayLog,
    lineups,
    rotations,
    swapLineup,
    swapRotation,
    isPitching,
    pitchPhase,
    gameState,
    setBaserunningControl,
    showDebugZones,
    toggleDebugZones,
    battingDrill,
    setBattingDrillOpen,
  } = useGameStore();

  const [expandedGroup, setExpandedGroup] = useState<SettingsGroupId | null>(null);
  const [selectedPanel, setSelectedPanel] = useState<SettingsPanelId | null>(null);

  useEffect(() => {
    if (!isSettingsMenuOpen) {
      setExpandedGroup(null);
      setSelectedPanel(null);
    }
  }, [isSettingsMenuOpen]);

  function close() {
    setExpandedGroup(null);
    setSelectedPanel(null);
    toggleSettingsMenu(false);
  }

  function panelBelongsToGroup(groupId: SettingsGroupId, panelId: SettingsPanelId | null): boolean {
    if (panelId === null) return false;
    if (groupId === 'reset') return panelId === 'reset';
    const group = SETTINGS_MENU_GROUPS.find((entry) => entry.id === groupId);
    return Boolean(group?.tabs.some((tab) => tab.id === panelId));
  }

  function toggleParent(groupId: SettingsGroupId) {
    if (groupId === 'reset') {
      setExpandedGroup(null);
      setSelectedPanel((current) => (current === 'reset' ? null : 'reset'));
      return;
    }
    if (expandedGroup === groupId) {
      setExpandedGroup(null);
      setSelectedPanel((current) =>
        panelBelongsToGroup(groupId, current) ? null : current,
      );
      return;
    }
    setExpandedGroup(groupId);
    setSelectedPanel(null);
  }

  function handleRestartCurrent() {
    if (isPitching) return;
    close();
    void resetGame();
  }

  function handleNewMatchup() {
    close();
    toggleTeamSelection(true);
  }

  function renderSelectedPanel(panelId: SettingsPanelId) {
    switch (panelId) {
      case 'lineups':
        return <LineupPanel lineups={lineups} onSwapLineup={swapLineup} embedded />;
      case 'rotation':
        return <RotationBullpenPanel rotations={rotations} onSwapRotation={swapRotation} embedded />;
      case 'boxscore':
        return <BoxScorePanel />;
      case 'feed':
        return <PitchFeedPanel embedded />;
      case 'trajectory':
        return <TrajectoryPanel embedded />;
      case 'strategy':
        return <StrategyPanel embedded />;
      case 'reset':
        return renderResetConfirm();
      default:
        return null;
    }
  }

  function renderResetConfirm() {
    return (
      <View style={styles.resetCard}>
        <Text style={styles.resetTitle}>RESET GAME?</Text>
        <Text style={styles.resetDescription}>
          Choose an action. Restarting clears the current score, count, and
          play-by-play log for this matchup.
        </Text>

        <TouchableOpacity
          onPress={handleRestartCurrent}
          disabled={isPitching}
          activeOpacity={0.75}
          style={[
            styles.resetAction,
            styles.restartAction,
            isPitching && styles.treeRowDisabled,
          ]}
          accessibilityLabel={RESET_GAME_ACTIONS[0].label}
        >
          <Text style={styles.restartActionTitle}>{RESET_GAME_ACTIONS[0].label}</Text>
          <Text style={styles.resetActionText}>
            {isPitching
              ? 'Wait for the current pitch to finish'
              : 'Start the same matchup over from a fresh scorebug'}
          </Text>
        </TouchableOpacity>

        <TouchableOpacity
          onPress={handleNewMatchup}
          activeOpacity={0.75}
          style={[styles.resetAction, styles.matchupAction]}
          accessibilityLabel={RESET_GAME_ACTIONS[1].label}
        >
          <Text style={styles.matchupActionTitle}>{RESET_GAME_ACTIONS[1].label}</Text>
          <Text style={styles.resetActionText}>
            Open team selection to pick home & away teams and start fresh
          </Text>
        </TouchableOpacity>

        <TouchableOpacity
          onPress={() => setSelectedPanel(null)}
          activeOpacity={0.75}
          style={styles.resetCancel}
        >
          <Text style={styles.resetCancelText}>Cancel</Text>
        </TouchableOpacity>
      </View>
    );
  }

  const optionalBattingRow = SHOW_BATTING_PRACTICE ? (
    <TouchableOpacity
      onPress={() => {
        close();
        setBattingDrillOpen(true);
      }}
      disabled={Platform.OS !== 'web'}
      activeOpacity={0.75}
      style={[styles.treeRow, Platform.OS !== 'web' && styles.treeRowDisabled]}
    >
      <Text style={[styles.parentLabel, { color: Colors.gameday.accentCyan }]}>
        {battingDrill?.active ? 'BATTING DRILL' : 'BATTING PRACTICE'}
      </Text>
    </TouchableOpacity>
  ) : null;

  return (
    <Modal
      visible={isSettingsMenuOpen}
      transparent
      animationType="fade"
      onRequestClose={close}
    >
      <TouchableOpacity style={styles.overlay} activeOpacity={1} onPress={close}>
        <TouchableOpacity activeOpacity={1} style={styles.dialog}>
          {/* Header */}
          <View style={styles.headerRow}>
            <View style={styles.headerLeft} />
            <TouchableOpacity
              onPress={close}
              style={styles.closeBtn}
              accessibilityLabel="Close settings menu"
            >
              <Text style={styles.closeBtnText}>CLOSE</Text>
            </TouchableOpacity>
          </View>

          <ScrollView
            style={styles.body}
            contentContainerStyle={styles.bodyContent}
            showsVerticalScrollIndicator={false}
            nestedScrollEnabled
          >
            <View style={styles.runnerControlSection}>
              <Text style={styles.runnerControlTitle}>BASERUNNING CONTROL</Text>
              {(['home', 'away'] as const).map((team) => {
                const currentMode = gameState?.baserunning_control?.[team] ?? 'AUTO';
                const disabled = isPitching || pitchPhase !== 'IDLE';
                return (
                  <View key={team} style={styles.runnerControlRow}>
                    <Text style={styles.runnerControlTeam}>{team.toUpperCase()}</Text>
                    <View style={styles.runnerControlOptions}>
                      {(['AUTO', 'MANUAL'] as const).map((mode) => {
                        const active = currentMode === mode;
                        return (
                          <TouchableOpacity
                            key={mode}
                            onPress={() => void setBaserunningControl(team, mode)}
                            disabled={disabled}
                            activeOpacity={0.75}
                            style={[
                              styles.runnerControlOption,
                              active && styles.runnerControlOptionActive,
                              disabled && styles.treeRowDisabled,
                            ]}
                            accessibilityLabel={`${team} baserunning ${mode.toLowerCase()}`}
                          >
                            <Text
                              style={[
                                styles.runnerControlOptionText,
                                active && styles.runnerControlOptionTextActive,
                              ]}
                            >
                              {mode}
                            </Text>
                          </TouchableOpacity>
                        );
                      })}
                    </View>
                  </View>
                );
              })}
            </View>

            <View style={styles.runnerControlSection}>
              <View style={styles.runnerControlRow}>
                <Text style={styles.runnerControlTitle}>FIELDING ZONES</Text>
                <View style={styles.runnerControlOptions}>
                  {([true, false] as const).map((enabled) => {
                    const active = showDebugZones === enabled;
                    const label = enabled ? 'ON' : 'OFF';
                    return (
                      <TouchableOpacity
                        key={label}
                        onPress={() => {
                          if (showDebugZones !== enabled) {
                            toggleDebugZones();
                          }
                        }}
                        activeOpacity={0.75}
                        style={[
                          styles.runnerControlOption,
                          active && styles.runnerControlOptionActive,
                        ]}
                        accessibilityRole="button"
                        accessibilityLabel={`Fielding zones ${label.toLowerCase()}`}
                        accessibilityState={{ selected: active }}
                      >
                        <Text
                          style={[
                            styles.runnerControlOptionText,
                            active && styles.runnerControlOptionTextActive,
                          ]}
                        >
                          {label}
                        </Text>
                      </TouchableOpacity>
                    );
                  })}
                </View>
              </View>
            </View>

            {SETTINGS_MENU_GROUPS.map((group) => {
              const accent = ACCENT_BY_KEY[group.accentKey];
              const children = groupChildren(group);
              const hasChildren = children.length > 0;
              const isExpanded = expandedGroup === group.id;
              const groupPanelSelected = panelBelongsToGroup(group.id, selectedPanel);
              const isResetOpen = group.id === 'reset' && selectedPanel === 'reset';

              return (
                <View key={group.id} style={styles.groupBlock}>
                  <TouchableOpacity
                    onPress={() => toggleParent(group.id)}
                    activeOpacity={0.75}
                    style={styles.treeRow}
                    accessibilityRole="button"
                    accessibilityState={{ expanded: hasChildren ? isExpanded : isResetOpen }}
                  >
                    <Text style={[styles.parentLabel, { color: accent }]}>
                      {group.label}
                    </Text>
                    {hasChildren ? (
                      <Text style={[styles.disclosure, { color: accent }]}>
                        {isExpanded ? '▼' : '▶'}
                      </Text>
                    ) : null}
                  </TouchableOpacity>

                  {hasChildren && isExpanded && (
                    <View style={styles.childList}>
                      {children.map((child) => {
                        const active = selectedPanel === child.id;
                        return (
                          <TouchableOpacity
                            key={child.id}
                            onPress={() => setSelectedPanel(child.id as SettingsPanelId)}
                            activeOpacity={0.75}
                            style={[styles.childRow, active && styles.childRowActive]}
                            accessibilityRole="button"
                            accessibilityState={{ selected: active }}
                          >
                            <Text
                              style={[
                                styles.childLabel,
                                active && { color: accent, fontWeight: '800' },
                              ]}
                            >
                              {child.label}
                            </Text>
                          </TouchableOpacity>
                        );
                      })}
                    </View>
                  )}

                  {groupPanelSelected && selectedPanel && (
                    <View style={styles.inlinePanel}>
                      {renderSelectedPanel(selectedPanel)}
                    </View>
                  )}
                </View>
              );
            })}

            {optionalBattingRow}

            {gamedayLog.length > 0 && (
              <Text style={styles.footerMeta}>
                {gamedayLog.length} pitch packet{gamedayLog.length === 1 ? '' : 's'} logged this session
              </Text>
            )}
          </ScrollView>
        </TouchableOpacity>
      </TouchableOpacity>
    </Modal>
  );
}

// ─── Styles ──────────────────────────────────────────────────────────────────

const styles = StyleSheet.create({
  overlay: {
    flex: 1,
    backgroundColor: 'rgba(0,0,0,0.75)',
    justifyContent: 'center',
    alignItems: 'center',
    padding: 16,
  },
  dialog: {
    backgroundColor: Colors.bgDeep,
    borderRadius: 16,
    width: '100%',
    maxWidth: 480,
    maxHeight: '90%',
    padding: 14,
    gap: 8,
    borderWidth: 1,
    borderColor: Colors.borderPrimary,
  },
  headerRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
  },
  headerLeft: {
    flex: 1,
  },
  closeBtn: {
    paddingHorizontal: 8,
    paddingVertical: 4,
    borderRadius: 6,
    borderWidth: 1,
    borderColor: Colors.borderPrimary,
  },
  closeBtnText: {
    fontSize: 10,
    fontWeight: '800',
    color: Colors.textSecondary,
  },
  body: {
    flexShrink: 1,
  },
  bodyContent: {
    gap: 2,
    paddingBottom: 4,
  },
  groupBlock: {
    gap: 2,
  },
  treeRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingHorizontal: 10,
    paddingVertical: 11,
    borderRadius: 8,
    backgroundColor: Colors.bgCard,
  },
  treeRowDisabled: {
    opacity: 0.45,
  },
  parentLabel: {
    fontSize: 12,
    fontWeight: '800',
    letterSpacing: 0.7,
  },
  disclosure: {
    fontSize: 10,
    fontWeight: '800',
  },
  childList: {
    marginLeft: 12,
    paddingLeft: 12,
    borderLeftWidth: 1,
    borderLeftColor: Colors.borderSecondary,
    paddingVertical: 2,
  },
  childRow: {
    paddingVertical: 8,
    paddingHorizontal: 8,
    borderRadius: 6,
  },
  childRowActive: {
    backgroundColor: Colors.bgInput,
  },
  childLabel: {
    fontSize: 12,
    fontWeight: '600',
    color: Colors.textSecondary,
  },
  inlinePanel: {
    marginLeft: 12,
    marginTop: 4,
    marginBottom: 6,
    padding: 10,
    borderRadius: 10,
    borderWidth: 1,
    borderColor: Colors.borderPrimary,
    backgroundColor: Colors.bgCard,
    gap: 8,
  },
  footerMeta: {
    fontSize: 10,
    color: Colors.textMuted,
    textAlign: 'center',
    marginTop: 6,
  },
  resetCard: {
    gap: 10,
  },
  resetTitle: {
    fontSize: 13,
    fontWeight: '900',
    color: Colors.redLight,
    letterSpacing: 0.8,
  },
  resetDescription: {
    fontSize: 11,
    color: Colors.textSecondary,
    lineHeight: 16,
  },
  resetAction: {
    borderRadius: 10,
    borderWidth: 1,
    paddingHorizontal: 12,
    paddingVertical: 11,
    gap: 3,
  },
  restartAction: {
    borderColor: Colors.redLight,
    backgroundColor: 'rgba(255, 82, 82, 0.10)',
  },
  matchupAction: {
    borderColor: Colors.blue,
    backgroundColor: 'rgba(64, 196, 255, 0.10)',
  },
  restartActionTitle: {
    fontSize: 12,
    fontWeight: '900',
    color: Colors.redLight,
    letterSpacing: 0.5,
  },
  matchupActionTitle: {
    fontSize: 12,
    fontWeight: '900',
    color: Colors.blue,
    letterSpacing: 0.5,
  },
  resetActionText: {
    fontSize: 10,
    color: Colors.textSecondary,
  },
  resetCancel: {
    alignSelf: 'flex-end',
    paddingHorizontal: 12,
    paddingVertical: 7,
    borderRadius: 8,
    borderWidth: 1,
    borderColor: Colors.borderSecondary,
  },
  resetCancelText: {
    fontSize: 10,
    fontWeight: '800',
    color: Colors.textSecondary,
    letterSpacing: 0.4,
  },
  runnerControlSection: {
    marginBottom: 12,
    padding: 10,
    borderRadius: 10,
    borderWidth: 1,
    borderColor: Colors.borderPrimary,
    backgroundColor: Colors.bgCard,
    gap: 8,
  },
  runnerControlTitle: {
    fontSize: 11,
    fontWeight: '800',
    color: Colors.cyan,
    letterSpacing: 0.6,
  },
  runnerControlRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
  },
  runnerControlTeam: {
    fontSize: 12,
    fontWeight: '700',
    color: Colors.textPrimary,
  },
  runnerControlOptions: {
    flexDirection: 'row',
    gap: 6,
  },
  runnerControlOption: {
    paddingHorizontal: 10,
    paddingVertical: 5,
    borderRadius: 6,
    borderWidth: 1,
    borderColor: Colors.borderSecondary,
  },
  runnerControlOptionActive: {
    borderColor: Colors.cyan,
    backgroundColor: Colors.cyan,
  },
  runnerControlOptionText: {
    fontSize: 10,
    fontWeight: '800',
    color: Colors.textSecondary,
  },
  runnerControlOptionTextActive: {
    color: Colors.bgDeep,
  },
});
