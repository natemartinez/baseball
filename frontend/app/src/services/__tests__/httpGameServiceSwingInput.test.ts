import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { HttpGameService } from '../HttpGameService';
import type { SwingInputPayload } from '../../types/api';

describe('HttpGameService swing_input serialization', () => {
  it('sends swing_input on resolvePitch and practiceResolvePitch', async () => {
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
          game_state: {
            balls: 0,
            strikes: 1,
            outs: 0,
            bases: { first: null, second: null, third: null },
            strategy_intent: {},
          },
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      );
    }) as typeof fetch;

    try {
      const service = new HttpGameService('http://localhost:5050');
      const swingInput: SwingInputPayload = {
        aim_x: 0.15,
        aim_y: 2.45,
        timing_offset_ms: -12,
        charge: 0.75,
      };

      await service.resolvePitch('SWING', 'AUTO', undefined, swingInput);
      await service.practiceResolvePitch({
        batterDecision: 'SWING',
        batterApproach: 'AGGRESSIVE',
        swingInput,
      });

      assert.equal(calls.length, 2);
      assert.ok(calls[0].url.endsWith('/api/pitch/resolve'));
      assert.deepEqual(calls[0].body.swing_input, swingInput);
      assert.ok(calls[1].url.endsWith('/api/practice/pitch/resolve'));
      assert.deepEqual(calls[1].body.swing_input, swingInput);
      assert.equal(calls[1].body.batter_approach, 'AGGRESSIVE');
    } finally {
      globalThis.fetch = origFetch;
    }
  });
});
