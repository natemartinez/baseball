import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { useGameStore } from '../gameStore.ts';

const awaitingResolution = {
  status: 'success',
  phase: 'AWAITING_RUNNER_DECISIONS',
  play_id: 'p-1-throw',
  state_revision: 1,
  runner_decisions: [
    {
      decision_id: 'first:third:2',
      runner_id: 2,
      runner_name: 'Speedster',
      from_base: 'first',
      target_base: 'third',
      kind: 'EXTRA_BASE',
      options: ['ADVANCE', 'HOLD'],
      auto_intent: 'ADVANCE',
    },
  ],
  game_state: {
    balls: 0,
    strikes: 0,
    outs: 0,
    bases: { first: { id: 2, name: 'Speedster' }, second: null, third: null },
    strategy_intent: {},
  },
  pitch_details: {
    pitch_name: '4-Seam Fastball',
    pitch_result: 'SINGLE',
    batter_decision: 'SWING',
    intended_zone: 'heart',
    actual_zone: 'heart',
    description: 'Single.',
  },
};

describe('gameStore runner decision phase', () => {
  it('holds awaiting runner decisions until submitted then moves to reacting', async () => {
    const calls: Array<Record<string, unknown>> = [];
    const origFetch = globalThis.fetch;
    globalThis.fetch = (async (_input: RequestInfo | URL, init?: RequestInit) => {
      const body = init?.body ? JSON.parse(String(init.body)) : {};
      calls.push(body);
      return new Response(
        JSON.stringify({
          status: 'success',
          phase: 'RESOLVED',
          play_id: 'p-1-final',
          state_revision: 2,
          game_state: {
            balls: 0,
            strikes: 0,
            outs: 0,
            bases: { first: null, second: { id: 2, name: 'Speedster' }, third: null },
            strategy_intent: {},
          },
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      );
    }) as typeof fetch;

    const prevState = useGameStore.getState();
    try {
      useGameStore.setState({
        pitchPhase: 'AWAITING_RUNNER_DECISIONS',
        pendingThrow: {
          phase: 'THROWN',
          throw_id: 'throw-1',
          game_state: awaitingResolution.game_state,
          pitch_details: awaitingResolution.pitch_details,
        } as never,
        pendingResolution: awaitingResolution as never,
        gameState: awaitingResolution.game_state as never,
        isPitching: true,
      });

      await useGameStore.getState().submitRunnerDecisions({ 'first:third:2': 'HOLD' });

      assert.equal(calls.length, 1);
      assert.deepEqual(calls[0].runner_decisions, { 'first:third:2': 'HOLD' });
      const state = useGameStore.getState();
      assert.equal(state.pitchPhase, 'REACTING');
      assert.equal(state.pendingResolution?.phase, 'RESOLVED');
    } finally {
      globalThis.fetch = origFetch;
      useGameStore.setState({
        pitchPhase: prevState.pitchPhase,
        pendingThrow: prevState.pendingThrow,
        pendingResolution: prevState.pendingResolution,
        gameState: prevState.gameState,
        isPitching: prevState.isPitching,
      });
    }
  });
});
