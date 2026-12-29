import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { useGameStore } from '../gameStore.ts';

describe('in-flight pitch resolution prefetch', () => {
  it('reuses prefetched resolve response without issuing a duplicate fetch request', async () => {
    const calls: Array<{ url: string; body: Record<string, unknown> }> = [];
    const origFetch = globalThis.fetch;
    globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input.toString();
      const body = init?.body ? JSON.parse(String(init.body)) : {};
      calls.push({ url, body });
      return new Response(
        JSON.stringify({
          status: 'success',
          phase: 'RESOLVED',
          play_id: 'play-prefetch-1',
          state_revision: 2,
          game_state: {
            balls: 0,
            strikes: 0,
            outs: 1,
            bases: { first: null, second: null, third: null },
            strategy_intent: {},
          },
          pitch_details: {
            pitch_name: '4-Seam Fastball',
            pitch_result: 'IN_PLAY_OUT',
            batter_decision: 'SWING',
            intended_zone: 'heart',
            actual_zone: 'heart',
            description: 'Fly out.',
          },
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      );
    }) as typeof fetch;

    const prevState = useGameStore.getState();
    try {
      useGameStore.setState({
        pitchPhase: 'IN_FLIGHT',
        battingDrill: null,
        pendingThrow: {
          phase: 'THROWN',
          throw_id: 'throw-prefetch-1',
          game_state: {
            balls: 0,
            strikes: 0,
            outs: 0,
            bases: { first: null, second: null, third: null },
            strategy_intent: {},
          },
        } as never,
        pendingResolution: null,
        gameState: {
          balls: 0,
          strikes: 0,
          outs: 0,
          bases: { first: null, second: null, third: null },
          strategy_intent: {},
        } as never,
        isPitching: true,
      });

      const prefetchFn = (useGameStore.getState() as { prefetchResolvePitch?: () => Promise<void> })
        .prefetchResolvePitch;
      assert.equal(typeof prefetchFn, 'function');

      await prefetchFn!();
      assert.equal(calls.length, 1);
      // Prefetch must keep pitchPhase in IN_FLIGHT until the animated pitch reaches home plate
      assert.equal(useGameStore.getState().pitchPhase, 'IN_FLIGHT');

      await useGameStore.getState().resolvePitch();
      assert.equal(calls.length, 1, 'resolvePitch must reuse prefetched response');
      assert.equal(useGameStore.getState().pitchPhase, 'REACTING');
      assert.equal(useGameStore.getState().pendingResolution?.play_id, 'play-prefetch-1');
    } finally {
      useGameStore.setState(prevState);
      globalThis.fetch = origFetch;
    }
  });
});
