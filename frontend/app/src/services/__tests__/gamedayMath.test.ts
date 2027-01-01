import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import type { GameState } from '../../types/api.ts';
import { calculateStrategyAndIntent } from '../strategyEngine.ts';
import { HttpGameService } from '../HttpGameService.ts';
import { useGameStore } from '../../store/gameStore.ts';
import {
  BALL_RADIUS_FT,
  CHASE_BORDER_FT,
  MAX_ERROR_RADIUS_TIERS,
  SHADOW_BORDER_FT,
  ZONE_Z_BOT,
  ZONE_Z_TOP,
  classifyGamedayZone,
  getMaxErrorRadiusInches,
  getZoneNominalTarget,
  getZoneTargetBounds,
  isRulebookStrike,
  resolveZoneBounds,
  sampleZoneTarget,
} from '../gamedayMath.ts';

describe('Gameday Math Radius Tiers', () => {
  it('has Elite (99) error radius of 3.00"', () => {
    assert.equal(getMaxErrorRadiusInches(99), 3.00);
  });

  it('evaluates exact anchor tiers proportionally scaled', () => {
    assert.equal(getMaxErrorRadiusInches(99), 3.00);
    assert.equal(getMaxErrorRadiusInches(90), 3.75);
    assert.equal(getMaxErrorRadiusInches(82), 4.50);
    assert.equal(getMaxErrorRadiusInches(68), 9.00);
    assert.equal(getMaxErrorRadiusInches(55), 13.50);
    assert.equal(getMaxErrorRadiusInches(40), 21.00);
  });

  it('interpolates linearly between tiers', () => {
    // 85 command is halfway between 90 (3.75) and 82 (4.50)
    // t = (90 - 85) / (90 - 82) = 5 / 8 = 0.625
    // radius = 3.75 + (4.50 - 3.75) * 0.625 = 4.21875
    const r85 = getMaxErrorRadiusInches(85);
    assert.ok(Math.abs(r85 - 4.21875) < 1e-4, `Expected ~4.219, got ${r85}`);
  });

  it('clamps commands outside [40, 99]', () => {
    assert.equal(getMaxErrorRadiusInches(20), 21.00);
    assert.equal(getMaxErrorRadiusInches(0), 21.00);
    assert.equal(getMaxErrorRadiusInches(120), 3.00);
  });
});

describe('resolveZoneBounds', () => {
  it('returns default [1.50, 3.50] for missing or partial bounds', () => {
    assert.deepEqual(resolveZoneBounds(), [ZONE_Z_BOT, ZONE_Z_TOP]);
    assert.deepEqual(resolveZoneBounds(undefined, undefined), [1.50, 3.50]);
    assert.deepEqual(resolveZoneBounds(null, null), [1.50, 3.50]);
    assert.deepEqual(resolveZoneBounds(1.78, null), [1.50, 3.50]);
    assert.deepEqual(resolveZoneBounds(null, 3.52), [1.50, 3.50]);
  });

  it('returns valid bounds unchanged', () => {
    assert.deepEqual(resolveZoneBounds(1.78, 3.52), [1.78, 3.52]);
    assert.deepEqual(resolveZoneBounds(1.45, 3.00), [1.45, 3.00]);
    assert.deepEqual(resolveZoneBounds(0.51, 5.49), [0.51, 5.49]);
  });

  it('falls back as a pair for 0.0, non-finite, inverted, or out-of-range bounds', () => {
    for (const [bot, top] of [
      [0.0, 3.50],
      [1.50, 0.0],
      [0.0, 0.0],
      [Number.NaN, 3.50],
      [1.50, Number.POSITIVE_INFINITY],
      [Number.NEGATIVE_INFINITY, 3.50],
      [3.50, 3.50],
      [3.60, 3.40],
      [0.50, 3.50],
      [1.50, 5.50],
    ]) {
      assert.deepEqual(resolveZoneBounds(bot, top), [1.50, 3.50]);
    }
  });
});

describe('per-batter rulebook strike & zone classification', () => {
  it('calls strikes against per-batter szBot and szTop', () => {
    const judgeBot = 1.78;
    const judgeTop = 3.52;
    const shortBot = 1.45;
    const shortTop = 3.00;

    assert.equal(isRulebookStrike(0.0, 1.60, shortBot, shortTop), true);
    assert.equal(isRulebookStrike(0.0, 1.60, judgeBot, judgeTop), false);

    assert.equal(isRulebookStrike(0.0, 3.45, judgeBot, judgeTop), true);
    assert.equal(isRulebookStrike(0.0, 3.45, shortBot, shortTop), false);

    assert.equal(isRulebookStrike(0.0, shortTop + BALL_RADIUS_FT - 1e-4, shortBot, shortTop), true);
    assert.equal(isRulebookStrike(0.0, shortTop + BALL_RADIUS_FT + 1e-4, shortBot, shortTop), false);
  });

  it('shifts dynamic HEART band [bot + 0.25*h, bot + 0.75*h] and outer bands', () => {
    // Short batter: [1.45, 3.00] -> h = 1.55 -> HEART z in [1.8375, 2.6125]
    const sBot = 1.45;
    const sTop = 3.00;
    assert.equal(classifyGamedayZone(0.0, 1.8375, sBot, sTop), 'HEART');
    assert.equal(classifyGamedayZone(0.0, 2.6125, sBot, sTop), 'HEART');
    assert.equal(classifyGamedayZone(0.0, 1.8374, sBot, sTop), 'SHADOW');
    assert.equal(classifyGamedayZone(0.0, 2.6126, sBot, sTop), 'SHADOW');
    assert.equal(classifyGamedayZone(0.0, 2.90), 'HEART');
    assert.equal(classifyGamedayZone(0.0, 2.90, sBot, sTop), 'SHADOW');

    // Judge: [1.78, 3.52] -> h = 1.74 -> HEART z in [2.215, 3.085]
    const jBot = 1.78;
    const jTop = 3.52;
    assert.equal(classifyGamedayZone(0.0, 2.215, jBot, jTop), 'HEART');
    assert.equal(classifyGamedayZone(0.0, 3.085, jBot, jTop), 'HEART');
    assert.equal(classifyGamedayZone(0.0, 2.05), 'HEART');
    assert.equal(classifyGamedayZone(0.0, 2.05, jBot, jTop), 'SHADOW');
    assert.equal(classifyGamedayZone(0.0, 3.05), 'SHADOW');
    assert.equal(classifyGamedayZone(0.0, 3.05, jBot, jTop), 'HEART');

    assert.equal(classifyGamedayZone(0.0, sTop + SHADOW_BORDER_FT + 0.01, sBot, sTop), 'CHASE');
    assert.equal(classifyGamedayZone(0.0, sTop + CHASE_BORDER_FT + 0.01, sBot, sTop), 'WASTE');
  });
});

describe('getZoneNominalTarget & batterSide mirroring', () => {
  it('flips *-in and *-away across X=0 for batterSide="L"', () => {
    const rUpperIn = getZoneNominalTarget('upper-in', undefined, undefined, 'R');
    const lUpperIn = getZoneNominalTarget('upper-in', undefined, undefined, 'L');
    assert.ok(rUpperIn.x < 0);
    assert.equal(lUpperIn.x, -rUpperIn.x);
    assert.equal(lUpperIn.z, rUpperIn.z);

    const rUpperAway = getZoneNominalTarget('upper-away', undefined, undefined, 'R');
    const lUpperAway = getZoneNominalTarget('upper-away', undefined, undefined, 'L');
    assert.ok(rUpperAway.x > 0);
    assert.equal(lUpperAway.x, -rUpperAway.x);

    const lChaseIn = getZoneNominalTarget('chase-in', undefined, undefined, 'L');
    const lChaseAway = getZoneNominalTarget('chase-away', undefined, undefined, 'L');
    assert.ok(lChaseIn.x > 0 && lChaseIn.category === 'CHASE');
    assert.ok(lChaseAway.x < 0 && lChaseAway.category === 'CHASE');
  });

  it('scales vertical coordinates cleanly to [szBot, szTop] while preserving [1.50, 3.50] defaults', () => {
    const defHeart = getZoneNominalTarget('heart');
    assert.deepEqual(defHeart, { x: 0.0, z: 2.50, category: 'HEART' });

    const shortHigh = getZoneNominalTarget('chase-high', 1.45, 3.00, 'L');
    assert.equal(shortHigh.x, 0);
    assert.ok(Math.abs(shortHigh.z - 3.35) < 1e-6);
    assert.equal(shortHigh.category, 'CHASE');

    const shortLow = getZoneNominalTarget('chase-low', 1.45, 3.00, 'L');
    assert.equal(shortLow.x, 0);
    assert.ok(Math.abs(shortLow.z - 1.00) < 1e-6);
    assert.equal(shortLow.category, 'CHASE');

    const shortUpperIn = getZoneNominalTarget('upper-in', 1.45, 3.00, 'L');
    assert.equal(shortUpperIn.x, 0.55);
    assert.ok(Math.abs(shortUpperIn.z - (1.45 + ((3.15 - 1.50) / 2.00) * 1.55)) < 1e-6);
    assert.equal(shortUpperIn.category, 'SHADOW');

    const [xMin, xMax, zMin, zMax] = getZoneTargetBounds('upper-in', 1.45, 3.00, 'L');
    assert.ok(xMin > 0 && xMax > xMin);
    assert.ok(Math.abs(zMax - 3.00) < 1e-6);
    assert.ok(Math.abs(zMin - (3.00 - 1.55 / 3)) < 1e-6);

    const sampled = sampleZoneTarget('upper-in', () => 0.5, 1.45, 3.00, 'L');
    assert.ok(sampled.x > 0);
    assert.equal(isRulebookStrike(sampled.x, sampled.z, 1.45, 3.00), true);
  });
});

function makeBaseGameState(overrides?: Partial<GameState>): GameState {
  return {
    inning: 1,
    top_bottom: 'TOP',
    outs: 0,
    balls: 0,
    strikes: 0,
    score: { home: 0, away: 0 },
    bases: { first: null, second: null, third: null },
    current_batter: {
      id: 10,
      name: 'Test Batter',
      jersey_number: 24,
      position: 'RF',
      team: 'Away',
      handedness: 'L',
      power: 80,
      contact: 75,
      vision: 75,
      traits: [],
      sz_bot: 1.45,
      sz_top: 3.00,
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
      id: 20,
      name: 'Test Pitcher',
      jersey_number: 31,
      position: 'SP',
      team: 'Home',
      throws: 'R',
      break_rating: 85,
      velocity_rating: 85,
      arm_strength: 85,
      control: 82,
      arsenal: [],
      stats: {
        pitches_thrown: 0,
        strikeouts: 0,
        walks: 0,
        hits_allowed: 0,
        runs_allowed: 0,
      },
    },
    game_over: false,
    home_team: 'Home',
    away_team: 'Away',
    ...overrides,
  };
}

describe('strategyEngine zone_xwoba classification', () => {
  it('uses neutral 0.315 (keeping lower-away/middle-away neutral), >=0.360 hot, <=0.270 cold, and preserves 0.0', () => {
    const state = makeBaseGameState();
    state.current_batter.zone_xwoba = {
      'upper-in': 0.360,
      'upper-away': 0.270,
      'lower-in': 0.0,
    };

    const decision = calculateStrategyAndIntent(state);
    const byZone = new Map(decision.zone_weights.map((z) => [z.zone, z]));

    assert.equal(byZone.get('upper-in')?.zone_type, 'HOT_ZONE');
    assert.equal(byZone.get('upper-away')?.zone_type, 'COLD_ZONE');
    assert.equal(byZone.get('lower-in')?.zone_type, 'COLD_ZONE');
    assert.equal(byZone.get('lower-away')?.zone_type, 'NEUTRAL_ZONE');
    assert.equal(byZone.get('middle-away')?.zone_type, 'NEUTRAL_ZONE');
    assert.equal(byZone.get('chase-low')?.zone_type, 'CHASE_ZONE');
  });
});

describe('HttpGameService ensureGamedayPacket per-batter zone math', () => {
  it('uses sz_bot, sz_top, and batterSide when synthesizing gameday_packet', async () => {
    const state = makeBaseGameState();
    const origFetch = globalThis.fetch;
    globalThis.fetch = (async () =>
      new Response(
        JSON.stringify({
          game_state: state,
          pitch_details: {
            pitch_name: '4-Seam Fastball',
            intended_zone: 'upper-in',
            target_x: 0.55,
            target_y: 2.73,
            location_x: 0.0,
            location_y: 2.90,
            velocity_mph: 96.0,
            pitch_result: 'CALLED_STRIKE',
            description: 'Called strike',
            exit_velocity_mph: 0,
            launch_angle_deg: 0,
          },
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      )) as typeof fetch;

    try {
      const service = new HttpGameService('http://localhost:5050');
      const res = await service.simAtBat();
      const pkt = res.pitch_details.gameday_packet;
      assert.ok(pkt);
      // LHB upper-in nominal target mirrors X to +0.55 and scales Z into [1.45, 3.00]
      assert.equal(pkt.intent.targetX, 0.55);
      assert.ok(Math.abs(pkt.intent.targetZ - (1.45 + ((3.15 - 1.50) / 2.00) * 1.55)) < 1e-6);
      // z = 2.90 is HEART under [1.50, 3.50], but SHADOW for [1.45, 3.00]
      assert.equal(pkt.execution.realizedZoneCategory, 'SHADOW');
      assert.equal(pkt.result.isStrike, true);
    } finally {
      globalThis.fetch = origFetch;
    }
  });
});

describe('gameStore setGloveTarget per-batter zone lookup', () => {
  it('resolves batter-relative zone and per-batter strike bounds', () => {
    const prev = useGameStore.getState();
    const state = makeBaseGameState();
    try {
      useGameStore.setState({ gameState: state });
      // +X top-right is upper-in for LHB; z=2.73 is inside [1.45, 3.00]
      useGameStore.getState().setGloveTarget(0.55, 2.73);
      assert.equal(useGameStore.getState().selectedTargetZone, 'upper-in');

      // z=3.20 is outside short batter's [1.45, 3.00] zone -> chase-high
      useGameStore.getState().setGloveTarget(0.0, 3.20);
      assert.equal(useGameStore.getState().selectedTargetZone, 'chase-high');

      // Switch hitter vs RHP bats LHB -> +X is still upper-in
      useGameStore.setState({
        gameState: {
          ...state,
          current_batter: { ...state.current_batter, handedness: 'S' },
          current_pitcher: { ...state.current_pitcher, throws: 'R' },
        },
      });
      useGameStore.getState().setGloveTarget(0.55, 2.73);
      assert.equal(useGameStore.getState().selectedTargetZone, 'upper-in');

      // Switch hitter vs LHP bats RHB -> +X is upper-away
      useGameStore.setState({
        gameState: {
          ...state,
          current_batter: { ...state.current_batter, handedness: 'S' },
          current_pitcher: { ...state.current_pitcher, throws: 'L' },
        },
      });
      useGameStore.getState().setGloveTarget(0.55, 2.73);
      assert.equal(useGameStore.getState().selectedTargetZone, 'upper-away');
    } finally {
      useGameStore.setState({
        gameState: prev.gameState,
        customTargetCoords: prev.customTargetCoords,
        selectedTargetZone: prev.selectedTargetZone,
      });
    }
  });
});
