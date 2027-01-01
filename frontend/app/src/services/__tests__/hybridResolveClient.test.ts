import { describe, it } from 'node:test';
import assert from 'node:assert';
import { HttpGameService } from '../HttpGameService.ts';
import type { GameState } from '../../types/api.ts';

function gameState(revision: number): GameState {
  return {
    inning: 1,
    top_bottom: 'TOP',
    outs: 0,
    balls: 0,
    strikes: 0,
    score: { home: 0, away: 0 },
    bases: { first: null, second: null, third: null },
    current_batter: {
      id: 1,
      name: 'Batter',
      jersey_number: 7,
      position: 'RF',
      team: 'Away',
      handedness: 'R',
      power: 70,
      contact: 70,
      vision: 70,
      zone_xwoba: {},
      stats: {
        at_bats: 0,
        hits: 0,
        rbis: 0,
        home_runs: 0,
        runs: 0,
        grounded_into_double_play: 0,
      },
    },
    current_pitcher: {
      id: 2,
      name: 'Pitcher',
      jersey_number: 26,
      position: 'SP',
      team: 'Home',
      throws: 'R',
      stamina: 80,
      control: 80,
      arsenal: [],
      stats: { pitches_thrown: 0, strikeouts: 0, walks: 0, hits_allowed: 0, runs_allowed: 0 },
    },
    game_over: false,
    home_team: 'Home',
    away_team: 'Away',
    state_revision: revision,
  };
}

describe('HttpGameService hybrid resolve contract', () => {
  it('sends action_id/prefer_patch and applies state_patch to the cached state', async () => {
    const calls: Array<{ url: string; body: Record<string, unknown> }> = [];
    const origFetch = globalThis.fetch;
    globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input.toString();
      const body = init?.body ? JSON.parse(String(init.body)) : {};
      calls.push({ url, body });
      if (url.endsWith('/api/pitch/resolve')) {
        return new Response(
          JSON.stringify({
            status: 'success',
            phase: 'RESOLVED',
            state_revision: 4,
            base_state_revision: 3,
            patch_applied: true,
            state_patch: { balls: 1, state_revision: 4 },
            pitch_details: {
              pitch_name: 'Four-Seam Fastball',
              velocity_mph: 95,
              spin_rpm: 2400,
              actual_zone: 'heart',
              batter_decision: 'TAKE',
              pitch_result: 'BALL',
              description: 'Ball',
              strategy_intent: {},
            },
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        );
      }
      if (url.endsWith('/api/state')) {
        return new Response(
          JSON.stringify({ teams: [], game: gameState(4), lineups: [], rotations: [] }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        );
      }
      if (url.includes('/api/teams')) {
        return new Response(JSON.stringify({ status: 'ok', teams: [], count: 0 }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      throw new Error(`unexpected url ${url}`);
    }) as typeof fetch;

    try {
      const service = new HttpGameService('http://localhost:5050');
      const baseState = gameState(3);
      const res = await service.resolvePitch(
        'TAKE',
        'AUTO',
        undefined,
        undefined,
        {
          actionId: 'action-123',
          preferPatch: true,
          clientState: baseState,
        },
      );
      assert.equal(calls.length, 1);
      assert.ok(calls[0].url.endsWith('/api/pitch/resolve'));
      assert.equal(calls[0].body.action_id, 'action-123');
      assert.equal(calls[0].body.prefer_patch, true);
      assert.equal(calls[0].body.client_state_revision, 3);
      assert.equal(res.game_state?.balls, 1);
      assert.equal(res.game_state?.state_revision, 4);
    } finally {
      globalThis.fetch = origFetch;
    }
  });

  it('caches static team lists per service instance while allowing explicit invalidation', async () => {
    let fetchCount = 0;
    const origFetch = globalThis.fetch;
    globalThis.fetch = (async (input: RequestInfo | URL) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.includes('/api/teams')) {
        fetchCount += 1;
        return new Response(JSON.stringify({ status: 'ok', teams: [], count: 0 }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      throw new Error(`unexpected url ${url}`);
    }) as typeof fetch;
    try {
      const service = new HttpGameService('http://localhost:5050');
      await service.getTeams();
      await service.getTeams();
      assert.equal(fetchCount, 1);
      service.clearStaticCaches();
      await service.getTeams();
      assert.equal(fetchCount, 2);
    } finally {
      globalThis.fetch = origFetch;
    }
  });
});
