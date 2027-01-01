import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import { indexTeamsAndStrategies, runPreloadStep, useGameStore } from '../gameStore.ts';
import type { TeamInfo } from '../../types/api.ts';

describe('indexTeamsAndStrategies', () => {
  it('builds O(1) lookup maps keyed by team id, abbreviation, and lowercase name', () => {
    const teams: TeamInfo[] = [
      {
        id: 1,
        name: 'New York Mets',
        abbreviation: 'NYM',
        strategy_profile: {
          team_id: 1,
          team_abbr: 'NYM',
          team_name: 'New York Mets',
          philosophy_label: 'Offspeed & Command',
          analytics: {
            pitch_category_multipliers: { Fastball: 0.9, Breaking: 1.2, OffSpeed: 1.3 },
            zone_type_multipliers: {},
            platoon_strictness: 1.2,
            chase_aggression: 1.1,
            plate_patience_logit: -0.1,
            shift_aggressiveness: 0.7,
            baserunning_aggression: 1.0,
          },
          manager: {
            aggression_when_behind: 1.0,
            momentum_sensitivity: 0.8,
            infield_in_bias: 0.8,
            no_doubles_bias: 0.8,
          },
        },
      },
    ];

    const { teamsById, teamStrategiesByKey } = indexTeamsAndStrategies(teams);
    assert.equal(teamsById[1]?.abbreviation, 'NYM');
    assert.equal(teamStrategiesByKey['NYM']?.philosophy_label, 'Offspeed & Command');
    assert.equal(teamStrategiesByKey['new york mets']?.team_id, 1);
  });

  it('transitions preload state from loading to error and resets cleanly on retry', async () => {
    const failed = await runPreloadStep(async () => {
      throw new Error('Backend offline');
    });
    assert.equal(failed.isPreloading, false);
    assert.equal(failed.preloadError, 'Backend offline');

    const recovered = await runPreloadStep(async () => undefined);
    assert.equal(recovered.isPreloading, false);
    assert.equal(recovered.preloadError, null);
  });

  it('hydrates teamsById and teamStrategiesByKey during loadInitialState and startNewGame', async () => {
    const originalFetch = globalThis.fetch;
    const sampleProfile = {
      team_id: 1,
      team_abbr: 'NYM',
      team_name: 'New York Mets',
      philosophy_label: 'Offspeed & Command',
      analytics: {
        pitch_category_multipliers: { Fastball: 0.9, Breaking: 1.2, OffSpeed: 1.3 },
        zone_type_multipliers: {},
        platoon_strictness: 1.2,
        chase_aggression: 1.1,
        plate_patience_logit: -0.1,
        shift_aggressiveness: 0.7,
        baserunning_aggression: 1.0,
      },
      manager: {
        aggression_when_behind: 1.0,
        momentum_sensitivity: 0.8,
        infield_in_bias: 0.8,
        no_doubles_bias: 0.8,
      },
    };
    const mockGame = {
      inning: 1,
      top_bottom: 'TOP',
      outs: 0,
      balls: 0,
      strikes: 0,
      score: { home: 0, away: 0 },
      bases: { first: null, second: null, third: null },
      current_batter: {
        id: 10,
        name: 'Batter',
        jersey_number: 1,
        position: 'CF',
        team: 'New York Yankees',
        power: 75,
        contact: 75,
        vision: 75,
        traits: [],
        zone_xwoba: {},
        stats: { at_bats: 0, hits: 0, rbis: 0, home_runs: 0 },
      },
      current_pitcher: {
        id: 20,
        name: 'Pitcher',
        jersey_number: 2,
        position: 'P',
        team: 'New York Mets',
        break_rating: 75,
        velocity_rating: 75,
        arm_strength: 75,
        control: 75,
        arsenal: [{
          name: 'Four-Seam Fastball',
          velocity_mph: 95,
          spin_rpm: 2300,
          break_rating: 75,
          control_rating: 75,
          statcast: { whiff_pct: 25, chase_pct: 28, gb_pct: 40, stuff_plus: 105, zone_pct: 50, run_value: 0 },
        }],
        stats: { pitches_thrown: 0, strikeouts: 0, walks: 0, hits_allowed: 0, runs_allowed: 0 },
      },
      game_over: false,
      home_team: 'New York Mets',
      away_team: 'New York Yankees',
      team_strategies: { 'New York Mets': sampleProfile },
    };

    globalThis.fetch = (async (input: string | URL | Request) => {
      const url = String(input);
      if (url.includes('api/teams')) {
        return new Response(
          JSON.stringify({
            status: 'ok',
            count: 1,
            teams: [{ id: 1, name: 'New York Mets', abbreviation: 'NYM', strategy_profile: sampleProfile }],
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        );
      }
      if (url.includes('api/start_game')) {
        return new Response(JSON.stringify(mockGame), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      return new Response(
        JSON.stringify({
          teams: ['New York Mets', 'New York Yankees'],
          game: mockGame,
          lineups: [],
          rotations: [],
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      );
    }) as typeof fetch;

    try {
      await useGameStore.getState().loadInitialState();
      let state = useGameStore.getState();
      assert.equal(state.loadingState, 'success');
      assert.equal(state.teamsById[1]?.abbreviation, 'NYM');
      assert.equal(state.teamStrategiesByKey['NYM']?.philosophy_label, 'Offspeed & Command');
      assert.equal(state.teamStrategiesByKey['new york mets']?.team_id, 1);

      await useGameStore.getState().startNewGame(1, 2);
      state = useGameStore.getState();
      assert.equal(state.loadingState, 'success');
      assert.equal(state.teamsById[1]?.name, 'New York Mets');
      assert.equal(state.teamStrategiesByKey['NYM']?.philosophy_label, 'Offspeed & Command');
    } finally {
      globalThis.fetch = originalFetch;
    }
  });
});
