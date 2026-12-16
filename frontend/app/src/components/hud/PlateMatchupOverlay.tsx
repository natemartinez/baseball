import React, { useEffect, useRef, useState } from 'react';
import { Animated, StyleSheet, View } from 'react-native';
import { QuickPlayerInfo } from './QuickPlayerInfo';
import { MatchupWinner } from './MatchupWinner';
import {
  PLATE_MATCHUP_HEIGHT,
  PLATE_MATCHUP_TIMING,
  buildAtBatKey,
  type AtBatKeyInput,
} from './plateMatchupState';

interface PlateMatchupOverlayProps {
  gameState?: (AtBatKeyInput & { game_over?: boolean }) | null;
}

export function PlateMatchupOverlay({ gameState }: PlateMatchupOverlayProps) {
  const atBatKey = gameState?.game_over ? null : buildAtBatKey(gameState);
  const [visible, setVisible] = useState(false);
  const quickInfoOpacity = useRef(new Animated.Value(0)).current;
  const winnerOpacity = useRef(new Animated.Value(0)).current;
  const containerOpacity = useRef(new Animated.Value(0)).current;
  const lastAtBatKeyRef = useRef<string | null>(null);

  useEffect(() => {
    if (!atBatKey) {
      setVisible(false);
      lastAtBatKeyRef.current = null;
      return;
    }

    if (atBatKey === lastAtBatKeyRef.current) {
      return;
    }
    lastAtBatKeyRef.current = atBatKey;

    setVisible(true);
    containerOpacity.setValue(1);
    quickInfoOpacity.setValue(1);
    winnerOpacity.setValue(0);

    const sequence = Animated.sequence([
      Animated.delay(PLATE_MATCHUP_TIMING.quickInfoHoldMs),
      Animated.parallel([
        Animated.timing(quickInfoOpacity, {
          toValue: 0,
          duration: PLATE_MATCHUP_TIMING.fadeMs,
          useNativeDriver: true,
        }),
        Animated.timing(winnerOpacity, {
          toValue: 1,
          duration: PLATE_MATCHUP_TIMING.fadeMs,
          useNativeDriver: true,
        }),
      ]),
      Animated.delay(PLATE_MATCHUP_TIMING.winnerHoldMs),
      Animated.parallel([
        Animated.timing(winnerOpacity, {
          toValue: 0,
          duration: PLATE_MATCHUP_TIMING.fadeMs,
          useNativeDriver: true,
        }),
        Animated.timing(containerOpacity, {
          toValue: 0,
          duration: PLATE_MATCHUP_TIMING.fadeMs,
          useNativeDriver: true,
        }),
      ]),
    ]);

    sequence.start(({ finished }) => {
      if (finished) {
        setVisible(false);
      }
    });

    return () => {
      sequence.stop();
    };
  }, [atBatKey, containerOpacity, quickInfoOpacity, winnerOpacity]);

  if (!visible) {
    return null;
  }

  return (
    <Animated.View
      style={[styles.card, { opacity: containerOpacity }]}
      pointerEvents="none"
    >
      <View style={styles.layerWrap}>
        <Animated.View style={[styles.sectionLayer, { opacity: quickInfoOpacity }]}>
          <QuickPlayerInfo />
        </Animated.View>
        <Animated.View style={[styles.sectionLayer, { opacity: winnerOpacity }]}>
          <MatchupWinner />
        </Animated.View>
      </View>
    </Animated.View>
  );
}

const styles = StyleSheet.create({
  card: {
    width: 280,
    height: PLATE_MATCHUP_HEIGHT,
    backgroundColor: 'rgba(15, 23, 42, 0.92)',
    borderRadius: 8,
    borderWidth: 1,
    borderColor: '#334155',
    paddingHorizontal: 12,
    paddingVertical: 6,
    boxShadow: '0px 4px 10px rgba(0, 0, 0, 0.45)',
    elevation: 8,
    overflow: 'hidden',
  },
  layerWrap: {
    flex: 1,
    position: 'relative',
  },
  sectionLayer: {
    position: 'absolute',
    top: 0,
    right: 0,
    bottom: 0,
    left: 0,
  },
});
