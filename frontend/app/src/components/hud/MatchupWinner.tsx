import React from 'react';
import { StyleSheet, Text, View } from 'react-native';

export function MatchupWinner() {
  return (
    <View style={styles.container}>
      <Text style={styles.title}>MATCHUP WINNER</Text>
      <Text style={styles.placeholder}>Matchup winner placeholder</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    gap: 4,
  },
  title: {
    color: '#60A5FA',
    fontSize: 10,
    fontWeight: '900',
    letterSpacing: 0.8,
  },
  placeholder: {
    color: '#CBD5E1',
    fontSize: 11,
    fontWeight: '600',
  },
});
