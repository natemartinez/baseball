import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { HttpGameService } from '../HttpGameService';

describe('HttpGameService baserunner control endpoints', () => {
  it('sends runner decisions and baserunning control requests', async () => {
    const calls: Array<{ url: string; body: Record<string, unknown> }> = [];
    const origFetch = globalThis.fetch;
    globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input.toString();
      const body = init?.body ? JSON.parse(String(init.body)) : {};
      calls.push({ url, body });
      if (url.endsWith('/api/pitch/resolve_runners')) {
        return new Response(
          JSON.stringify({
            status: 'success',
            phase: 'RESOLVED',
            game_state: {
              balls: 0,
              strikes: 1,
              outs: 1,
              bases: { first: null, second: null, third: null },
              strategy_intent: {},
            },
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        );
      }
      return new Response(
        JSON.stringify({
          status: 'success',
          teams: [],
          game: {
            balls: 0,
            strikes: 0,
            outs: 0,
            bases: { first: null, second: null, third: null },
            baserunning_control: { home: 'MANUAL', away: 'AUTO' },
            strategy_intent: {},
          },
          lineups: [],
          rotations: [],
          baserunning_control: { home: 'MANUAL', away: 'AUTO' },
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      );
    }) as typeof fetch;

    try {
      const service = new HttpGameService('http://localhost:5050');
      const clientState = {
        state_revision: 3,
      } as never;

      await service.resolveRunnerDecisions(
        { 'first:third:2': 'ADVANCE' },
        { actionId: 'act-1', preferPatch: true, clientState },
      );
      const control = await service.setBaserunningControl('home', 'MANUAL');

      assert.equal(calls.length, 2);
      assert.ok(calls[0].url.endsWith('/api/pitch/resolve_runners'));
      assert.deepEqual(calls[0].body.runner_decisions, { 'first:third:2': 'ADVANCE' });
      assert.equal(calls[0].body.action_id, 'act-1');
      assert.equal(calls[0].body.prefer_patch, true);
      assert.equal(calls[0].body.client_state_revision, 3);
      assert.ok(calls[1].url.endsWith('/api/baserunning/control'));
      assert.deepEqual(calls[1].body, { team: 'home', mode: 'MANUAL' });
      assert.deepEqual(control.baserunning_control, { home: 'MANUAL', away: 'AUTO' });
    } finally {
      globalThis.fetch = origFetch;
    }
  });
});
