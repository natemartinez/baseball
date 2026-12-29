import React, { useEffect, useMemo, useState } from 'react';
import { StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { useGameStore } from '../../store/gameStore';
import type { RunnerDecisionIntent } from '../../types/api';
import { Colors } from '../../theme/colors';

const INTENT_LABELS: Record<RunnerDecisionIntent, string> = {
  AUTO: 'AUTO',
  ADVANCE: 'SEND',
  HOLD: 'HOLD',
  TAG_UP: 'TAG UP',
  RETURN: 'RETURN',
};

const BASE_LABELS: Record<string, string> = {
  first: '1st',
  second: '2nd',
  third: '3rd',
};

export function RunnerDecisionPanel() {
  const pendingResolution = useGameStore((s) => s.pendingResolution);
  const submitRunnerDecisions = useGameStore((s) => s.submitRunnerDecisions);
  const decisions = pendingResolution?.runner_decisions ?? [];
  const [selections, setSelections] = useState<Record<string, RunnerDecisionIntent>>({});
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    const initial: Record<string, RunnerDecisionIntent> = {};
    for (const decision of decisions) {
      initial[decision.decision_id] = 'AUTO';
    }
    setSelections(initial);
    setSubmitting(false);
  }, [pendingResolution?.play_id, decisions.length]);

  const visible = useMemo(
    () => decisions.length > 0 && pendingResolution?.phase === 'AWAITING_RUNNER_DECISIONS',
    [decisions.length, pendingResolution?.phase],
  );

  if (!visible) return null;

  const choose = (decisionId: string, intent: RunnerDecisionIntent) => {
    setSelections((current) => ({ ...current, [decisionId]: intent }));
  };

  const handleSubmit = async () => {
    if (submitting) return;
    setSubmitting(true);
    try {
      await submitRunnerDecisions(selections);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <View style={styles.overlay} pointerEvents="box-none">
      <View style={styles.panel}>
        <Text style={styles.title}>RUNNER DECISION</Text>
        {decisions.map((decision) => {
          const selected = selections[decision.decision_id] ?? 'AUTO';
          const options: RunnerDecisionIntent[] = [
            'AUTO',
            ...decision.options.filter((option) => option !== 'AUTO'),
          ];
          return (
            <View key={decision.decision_id} style={styles.row}>
              <Text style={styles.runnerLabel}>
                {decision.runner_name}
                {'  '}
                {BASE_LABELS[decision.from_base] ?? decision.from_base}
                {' → '}
                {decision.target_base}
              </Text>
              <View style={styles.buttonRow}>
                {options.map((option) => {
                  const active = selected === option;
                  return (
                    <TouchableOpacity
                      key={option}
                      onPress={() => choose(decision.decision_id, option)}
                      disabled={submitting}
                      activeOpacity={0.75}
                      style={[
                        styles.optionButton,
                        active && styles.optionButtonActive,
                      ]}
                      accessibilityLabel={`${decision.runner_name} ${INTENT_LABELS[option] ?? option}`}
                    >
                      <Text
                        style={[
                          styles.optionText,
                          active && styles.optionTextActive,
                        ]}
                      >
                        {INTENT_LABELS[option] ?? option}
                      </Text>
                    </TouchableOpacity>
                  );
                })}
              </View>
            </View>
          );
        })}
        <TouchableOpacity
          style={[styles.submitButton, submitting && styles.submitDisabled]}
          onPress={() => void handleSubmit()}
          disabled={submitting}
          activeOpacity={0.75}
          accessibilityLabel="Confirm runner decisions"
        >
          <Text style={styles.submitText}>{submitting ? 'RESOLVING...' : 'CONFIRM'}</Text>
        </TouchableOpacity>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  overlay: {
    position: 'absolute',
    left: 0,
    right: 0,
    top: 0,
    bottom: 0,
    alignItems: 'center',
    justifyContent: 'center',
    zIndex: 40,
  },
  panel: {
    width: '88%',
    maxWidth: 360,
    backgroundColor: Colors.bgSurface,
    borderRadius: 12,
    borderWidth: 1,
    borderColor: Colors.cyan,
    padding: 14,
  },
  title: {
    color: Colors.cyan,
    fontSize: 13,
    fontWeight: '800',
    letterSpacing: 1,
    marginBottom: 8,
  },
  row: {
    marginBottom: 10,
  },
  runnerLabel: {
    color: Colors.textPrimary,
    fontSize: 13,
    fontWeight: '700',
    marginBottom: 6,
  },
  buttonRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: 6,
  },
  optionButton: {
    paddingHorizontal: 10,
    paddingVertical: 6,
    borderRadius: 6,
    borderWidth: 1,
    borderColor: Colors.borderPrimary,
    backgroundColor: Colors.bgCard,
  },
  optionButtonActive: {
    borderColor: Colors.cyan,
    backgroundColor: Colors.cyan,
  },
  optionText: {
    color: Colors.textPrimary,
    fontSize: 11,
    fontWeight: '700',
  },
  optionTextActive: {
    color: '#061018',
  },
  submitButton: {
    marginTop: 4,
    paddingVertical: 9,
    borderRadius: 8,
    backgroundColor: Colors.cyan,
    alignItems: 'center',
  },
  submitDisabled: {
    opacity: 0.6,
  },
  submitText: {
    color: '#061018',
    fontSize: 12,
    fontWeight: '800',
    letterSpacing: 0.8,
  },
});
