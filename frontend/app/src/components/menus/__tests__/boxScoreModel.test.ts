import { describe, it } from 'node:test';
import assert from 'node:assert';
import type { BoxScore, GameState, TeamLineup } from '../../../types/api.ts';
import { buildBoxScoreModel } from '../boxScoreModel.ts';

function makeGameState(overrides: Record<string, unknown> = {}): GameState {
  return {
    inning: 3,
    top_bottom: 'TOP',
    outs: 1,
    balls: 1,
    strikes: 2,
    score: { home: 2, away: 1 },
    bases: { first: null, second: null, third: null },
    game_over: false,
    home_team: 'New York Mets',
    away_team: 'New York Yankees',
    current_batter: {
      id: 201,
      name: 'Aaron Judge',
      jersey_number: 99,
      position: 'RF',
      team: 'New York Yankees',
      handedness: 'R',
      power: 99,
      contact: 72,
      vision: 74,
      zone_xwoba: {},
      stats: { at_bats: 2, hits: 1, rbis: 1, home_runs: 0, runs: 1, grounded_into_double_play: 0 },
    },
    current_pitcher: {
      id: 101,
      name: 'Nolan McLean',
      jersey_number: 26,
      position: 'SP',
      team: 'New York Mets',
      throws: 'R',
      control: 82,
      stamina: 88,
      arsenal: [],
      stats: { pitches_thrown: 34, strikeouts: 3, walks: 1, hits_allowed: 2, runs_allowed: 1 },
    },
    ...overrides,
  } as unknown as GameState;
}

const LINEUPS = [
  {
    team_id: 1,
    team_name: 'New York Mets',
    lineup: [
      {
        batting_order: 1,
        player: { id: 301, name: 'Francisco Lindor', jersey_number: 12, position: 'SS' },
        ratings: 'PWR 70',
      },
    ],
  },
  {
    team_id: 2,
    team_name: 'New York Yankees',
    lineup: [
      {
        batting_order: 1,
        player: { id: 201, name: 'Aaron Judge', jersey_number: 99, position: 'RF' },
        ratings: 'PWR 99',
      },
      {
        batting_order: 2,
        player: { id: 203, name: 'Giancarlo Stanton', jersey_number: 27, position: 'DH' },
        ratings: 'PWR 99',
      },
    ],
  },
] as unknown as TeamLineup[];

describe('buildBoxScoreModel', () => {
  it('returns null when there is no game state', () => {
    assert.strictEqual(buildBoxScoreModel(null, []), null);
  });

  it('uses backend box_score when present', () => {
    const backendBox = {
      away: { team_name: 'Away', runs: 4, hits: 7, batters: [], pitchers: [] },
      home: { team_name: 'Home', runs: 2, hits: 5, batters: [], pitchers: [] },
    } as BoxScore;
    const model = buildBoxScoreModel(makeGameState({ box_score: backendBox }), LINEUPS);
    assert.strictEqual(model, backendBox);
  });

  it('falls back to lineups plus current batter/pitcher live stats', () => {
    const model = buildBoxScoreModel(makeGameState(), LINEUPS);
    assert.ok(model);
    assert.strictEqual(model.away.team_name, 'New York Yankees');
    assert.strictEqual(model.home.team_name, 'New York Mets');
    assert.strictEqual(model.away.runs, 1);
    assert.strictEqual(model.home.runs, 2);
    assert.strictEqual(model.away.batters.length, 2);
    assert.strictEqual(model.away.batters[0].name, 'Aaron Judge');
    assert.strictEqual(model.away.batters[0].at_bats, 2);
    assert.strictEqual(model.away.batters[0].hits, 1);
    assert.strictEqual(model.away.batters[0].rbis, 1);
    assert.strictEqual(model.away.batters[0].runs, 1);
    assert.strictEqual(model.away.batters[0].grounded_into_double_play, 0);
    assert.strictEqual(model.away.batters[1].at_bats, 0);
    assert.strictEqual(model.away.hits, 1);
    assert.strictEqual(model.away.pitchers.length, 0);
    assert.strictEqual(model.home.batters.length, 1);
    assert.strictEqual(model.home.hits, 0);
    assert.strictEqual(model.home.pitchers.length, 1);
    assert.strictEqual(model.home.pitchers[0].name, 'Nolan McLean');
    assert.strictEqual(model.home.pitchers[0].pitches_thrown, 34);
    assert.strictEqual(model.home.pitchers[0].strikeouts, 3);
  });
});
