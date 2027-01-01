import React, { useMemo, useState } from 'react';
import { View, Text, Modal, TouchableOpacity, ScrollView, StyleSheet } from 'react-native';
import { useGameStore } from '../../store/gameStore';
import { StrategyDeciderWidget } from '../hud/StrategyDeciderWidget';
import { StrikeZoneGridWidget } from '../hud/StrikeZoneGridWidget';
import { resolvePitchAnimation } from '../common/pitchAnimationResolver';
import { getZoneNominalTarget } from '../../services/gamedayMath';
import { resolveBatterSide } from '../gamefield/battingMath';
import { Colors } from '../../theme/colors';

interface StrategyPanelProps {
  embedded?: boolean;
  onClose?: () => void;
}

/**
 * AI Strategy & Pitch Decider content shared by the standalone modal and the
 * grouped Settings & Controls Analytics tab.
 */
export function StrategyPanel({ embedded = false, onClose }: StrategyPanelProps) {
  const {
    gameState,
    selectedPitchName,
    setSelectedPitchName,
    selectedTargetZone,
    setSelectedTargetZone,
    customTargetCoords,
    setGloveTarget,
    latestPitch,
    pitchFeed,
    currentAtBatPitches,
  } = useGameStore();

  const [pitchRadiusVisible, setPitchRadiusVisible] = useState(false);

  const strategyIntent = gameState?.strategy_intent ?? null;
  const currentBatter = gameState?.current_batter;
  const currentPitcher = gameState?.current_pitcher;

  const selectedPitchItem = useMemo(
    () => currentPitcher?.arsenal?.find((p) => p.name === selectedPitchName) ?? null,
    [currentPitcher?.arsenal, selectedPitchName],
  );
  const selectedPitchAnimation = useMemo(
    () => resolvePitchAnimation(selectedPitchItem),
    [selectedPitchItem],
  );
  const resolvedBatterSide = resolveBatterSide(
    currentBatter?.handedness,
    currentPitcher?.throws,
  );
  const szBot = currentBatter?.sz_bot;
  const szTop = currentBatter?.sz_top;
  const commandRating = selectedPitchItem?.control_rating ?? currentPitcher?.control ?? 82;
  const defaultGlove = getZoneNominalTarget(
    selectedTargetZone || 'heart',
    szBot,
    szTop,
    resolvedBatterSide,
  );
  const gloveTarget = customTargetCoords ?? { x: defaultGlove.x, z: defaultGlove.z };

  return (
    <View style={[styles.panel, embedded && styles.panelEmbedded]}>
      {!embedded && (
        <View style={styles.headerRow}>
          <View style={styles.headerLeft}>
            <View style={styles.radarDot} />
            <Text style={styles.title}>STRATEGY MENU</Text>
          </View>
          {onClose && (
            <TouchableOpacity
              onPress={onClose}
              style={styles.closeBtn}
              accessibilityLabel="Close strategy menu"
            >
              <Text style={styles.closeBtnText}>✕ CLOSE</Text>
            </TouchableOpacity>
          )}
        </View>
      )}

      <ScrollView
        style={styles.body}
        contentContainerStyle={styles.bodyContent}
        showsVerticalScrollIndicator={false}
        nestedScrollEnabled
      >
        {/* Current batter's strike zone */}
        {currentBatter && (
          <StrikeZoneGridWidget
            selectedZone={selectedTargetZone ?? ''}
            onSelectZone={setSelectedTargetZone}
            currentBatter={currentBatter}
            batterSide={resolvedBatterSide}
            szBot={szBot}
            szTop={szTop}
            latestPitch={latestPitch ?? pitchFeed[0]}
            atBatPitches={currentAtBatPitches}
            gloveTarget={gloveTarget}
            commandRating={commandRating}
            onSetGloveTarget={setGloveTarget}
            variant="selector"
            showPitchRadius={pitchRadiusVisible}
            selectedPitchAnimation={selectedPitchAnimation}
          />
        )}

        {strategyIntent ? (
          <StrategyDeciderWidget
            strategyIntent={strategyIntent}
            selectedPitchName={selectedPitchName}
            onSelectPitchName={(name) => {
              setSelectedPitchName(name);
              setPitchRadiusVisible(true);
            }}
          />
        ) : (
          <View style={styles.emptyBox}>
            <Text style={styles.emptyText}>
              No strategy available. Load the game or press Reset to initialize.
            </Text>
          </View>
        )}
      </ScrollView>
    </View>
  );
}

/**
 * StrategyMenuModal — Overlay menu that hosts the AI Strategy & Pitch Decider.
 *
 * Visibility is controlled by the store's isStrategyMenuOpen / toggleStrategyMenu
 * (mirrors the GamedayDevMenuModal pattern). The current batter's strike zone is
 * shown at the top; when no strategy intent is available the modal shows an empty
 * state instead of the decider widget.
 */
export function StrategyMenuModal() {
  const { isStrategyMenuOpen, toggleStrategyMenu } = useGameStore();

  return (
    <Modal
      visible={isStrategyMenuOpen}
      transparent
      animationType="fade"
      onRequestClose={() => toggleStrategyMenu(false)}
    >
      <TouchableOpacity
        style={styles.overlay}
        activeOpacity={1}
        onPress={() => toggleStrategyMenu(false)}
      >
        <TouchableOpacity activeOpacity={1} style={styles.dialog}>
          <StrategyPanel onClose={() => toggleStrategyMenu(false)} />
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
    maxHeight: '88%',
    padding: 14,
    gap: 10,
    borderWidth: 1,
    borderColor: Colors.borderPrimary,
  },
  panel: {
    gap: 10,
  },
  panelEmbedded: {
    flexShrink: 1,
  },
  headerRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
  },
  headerLeft: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 8,
  },
  radarDot: {
    width: 8,
    height: 8,
    borderRadius: 4,
    backgroundColor: Colors.green,
  },
  title: {
    fontSize: 13,
    fontWeight: '900',
    color: '#FFF',
    letterSpacing: 1.0,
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
    gap: 10,
    paddingBottom: 4,
  },
  emptyBox: {
    backgroundColor: Colors.bgInput,
    borderRadius: 10,
    padding: 24,
    alignItems: 'center',
    justifyContent: 'center',
  },
  emptyText: {
    color: Colors.textMuted,
    fontSize: 12,
    textAlign: 'center',
  },
});
